"""The book document format: read the saved HTML (the master copy), and turn it into a
printable page that stands alone, a .docx for Google Docs, RTF, or the editor's CSS.

A document on disk is an ordinary HTML file: a short fixed <head>, then a <body> with one
block per line, using only these shapes:

	<h1>…</h1>                      chapter header
	<h2>…</h2>                      section header
	<p>…</p>                        body paragraph
	<hr>                            dinkus
	<pre><code>…</code></pre>       code block
	<figure><img src="images/x.png" style="width: 3in"><figcaption>…</figcaption></figure>   picture with caption
	(the width is optional: without one, a picture is its own size; either way, no wider than the style allows)
	<div class="figure-row"><figure>…</figure><figure>…</figure>…</div>   pictures side by side
	(each picture at its own width, or if none has one, all one height filling the column; bottoms
	and captions lined up. On save the row is given its layout as style="grid-template-columns: …;
	width: …", worked out by row_widths)
	<div class="journal"><p>…</p>…</div>
	<div class="email" data-from="alice"><div class="email-from">…</div><div class="email-to">…</div><p>…</p>…</div>
	(data-from is the sender, written on save for book.css to colour the email by)
	<div class="footnotes"><div class="footnote" id="fn-ID"><a class="fnback" href="#fnref-ID">1</a><div class="footnote-text"><p>…</p>…</div></div>…</div>

Inline: <strong>, <em>, <code> (inline code), <br>, and footnote markers:
	<sup class="fnref"><a id="fnref-ID" href="#fn-ID">1</a></sup>

A footnote is a marker in the text and a note in the footnotes block, which comes last;
the two share an ID (any short string). The numbers written into the file are only for
reading it in a browser: the editor renumbers on every change, and the RTF export numbers
the markers in the order they appear. In blocks, a marker is the run (ID, {'fnref'}).

The <head> links to book.css, which the editor writes into the documents folder, so a
chapter opened straight from disk in a browser looks the way it does in the editor.
Every save reads the editor's blocks and writes the whole file afresh (blocks_to_html), so
each file is in this one form; the <head>, data-from and a row's layout are worked out
again each time. A save holding anything else is refused rather than have it lost.

A body paragraph may carry data-note="…": a note from the RTF importer about a paragraph
it could not match to a style. The editor lists these until they are dealt with; the RTF
export ignores them.
"""
import base64
import colorsys
import html as htmllib
import io
import json
import re
import struct
import zipfile
from html.parser import HTMLParser
from pathlib import Path

STYLES_PATH = Path(__file__).parent / 'styles.json'

# A run is (text, marks) where marks is a frozenset drawn from {'b', 'i', 'code'}.
MARK_TAGS = {'strong': 'b', 'b': 'b', 'em': 'i', 'i': 'i', 'code': 'code'}
TEXT_TAGS = {'h1': 'chapter', 'h2': 'section', 'p': 'para', 'pre': 'code'}


def load_styles():
	return json.loads(STYLES_PATH.read_text(encoding='utf-8'))


# ---------------------------------------------------------------- email senders
#
# Each folder of documents has a senders.json: [{"name": "ALICE", "color": "#b3261e"}, ...].
# An email whose From line is that name (capitals and spacing aside) is drawn in that colour.

SENDERS_FILE = 'senders.json'
COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}$')


def clean_senders(senders) -> list[dict]:
	"""Keep only well-formed entries, so nothing odd reaches the page's CSS or the RTF."""
	cleaned = []
	for sender in senders if isinstance(senders, list) else []:
		if not isinstance(sender, dict):
			continue
		name, color = str(sender.get('name') or '').strip(), str(sender.get('color') or '')
		if name and COLOR_RE.match(color):
			cleaned.append({'name': name, 'color': color.lower()})
	return cleaned


def load_senders(base_dir) -> list[dict]:
	try:
		return clean_senders(json.loads((Path(base_dir) / SENDERS_FILE).read_text(encoding='utf-8')))
	except (OSError, ValueError, TypeError):
		return []


def sender_key(name: str) -> str:
	return ' '.join(name.split()).casefold()


def text_color_on(color: str) -> str:
	"""White or black, whichever reads better on the given background colour."""
	r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
	return '#000000' if colorsys.rgb_to_yiq(r / 255, g / 255, b / 255)[0] > 0.6 else '#ffffff'


# ---------------------------------------------------------------- HTML -> blocks

DIV_KINDS = ('email-from', 'email-to', 'email', 'journal', 'footnotes', 'footnote', 'footnote-text', 'figure-row')
# the tags of the shapes above (img, a and sup are known only where those shapes have them)
KNOWN_TAGS = frozenset({'h1', 'h2', 'p', 'pre', 'code', 'div', 'figure', 'figcaption', 'hr', 'br', 'strong', 'b', 'em', 'i'})


class UnknownContent(ValueError):
	"""HTML holding something that isn't one of the format's shapes: see parse_html."""


def _id_after(prefix, value):
	"""The footnote ID in an id attribute like "fn-abc" (prefix "fn-"), or None."""
	if value and value.startswith(prefix):
		return value[len(prefix):] or None
	return None


class _DocParser(HTMLParser):
	def __init__(self):
		super().__init__(convert_charrefs=True)
		self.blocks = []
		self.container = None  # the email/journal/footnotes block being filled, if any
		self.figure = None  # the picture block being filled, if any
		self.row = None  # the row of pictures being filled, if any
		self.runs = None  # runs of the text block being read, if any
		self.kind = None
		self.import_note = None  # data-note on the text block being read: see the top of this file
		self.marks = []
		self.divs = []  # the kind of each open <div>, so each </div> closes the right thing
		self.note = None  # the footnote being read: {'id', 'paras'}
		self.in_marker = False  # inside a footnote marker, whose number is not text
		self.in_back = False  # inside a note's number (a.fnback), which isn't text either
		self.unknown = []  # what was passed over: tags not in the format, text outside any block

	def known(self, tag, classes):
		if tag == 'img':
			return self.figure is not None
		if tag == 'a':
			return self.in_marker or 'fnback' in classes
		if tag == 'sup':
			return 'fnref' in classes
		return tag in KNOWN_TAGS

	def handle_starttag(self, tag, attrs):
		attrs = dict(attrs)
		classes = (attrs.get('class') or '').split()
		if not self.known(tag, classes):
			self.unknown.append(f'<{tag}>')
		if tag in TEXT_TAGS:
			self._open(TEXT_TAGS[tag], attrs.get('data-note'))
		elif tag == 'div':
			kind = next((k for k in DIV_KINDS if k in classes), None)
			self.divs.append(kind)
			if kind == 'email-from':
				self._open('from')
			elif kind == 'email-to':
				self._open('to')
			elif kind == 'email':
				self.container = {'type': 'email', 'from': [], 'to': [], 'paras': []}
			elif kind == 'journal':
				self.container = {'type': 'journal', 'paras': []}
			elif kind == 'footnotes':
				self.container = {'type': 'footnotes', 'notes': []}
			elif kind == 'footnote':
				self.note = {'id': _id_after('fn-', attrs.get('id')), 'paras': []}
			elif kind == 'figure-row':
				# (its style, the layout written on save, is worked out afresh each time)
				self.row = {'type': 'figures', 'figures': []}
		elif tag == 'sup' and 'fnref' in classes:
			self.in_marker = True
		elif tag == 'a' and self.in_marker:
			marker = _id_after('fnref-', attrs.get('id'))
			if marker and self.runs is not None:
				self.runs.append((marker, frozenset({'fnref'})))
		elif tag == 'a' and 'fnback' in classes:
			self.in_back = True
		elif tag == 'figure':
			self.figure = {'type': 'figure', 'src': None, 'runs': []}
		elif tag == 'img' and self.figure is not None:
			self.figure['src'] = attrs.get('src')
			width = re.search(r'(?:^|;)\s*width\s*:\s*([\d.]+)in', attrs.get('style') or '')
			self.figure['width_in'] = float(width.group(1)) if width else None
		elif tag == 'figcaption':
			self._open('caption')
		elif tag == 'hr':
			self.blocks.append({'type': 'dinkus'})
		elif tag == 'br':
			self.handle_data('\n')
		elif tag in MARK_TAGS and self.kind != 'code':
			self.marks.append(MARK_TAGS[tag])

	def handle_endtag(self, tag):
		if tag in TEXT_TAGS or tag == 'figcaption':
			self._close()
		elif tag == 'div':
			kind = self.divs.pop() if self.divs else None
			if kind in ('email-from', 'email-to'):
				self._close()
			elif kind == 'figure-row' and self.row is not None:
				figures = self.row['figures']  # a row needs two pictures: one is just a picture
				self.blocks.extend([self.row] if len(figures) > 1 else figures)
				self.row = None
			elif kind == 'footnote' and self.note is not None:
				if self.note['id'] and self.container and self.container['type'] == 'footnotes':
					self.container['notes'].append(self.note)
				self.note = None
			elif kind in ('email', 'journal', 'footnotes') and self.container is not None:
				self.blocks.append(self.container)
				self.container = None
		elif tag == 'sup' and self.in_marker:
			self.in_marker = False
		elif tag == 'a':
			self.in_back = False
		elif tag == 'figure' and self.figure is not None:
			(self.row['figures'] if self.row is not None else self.blocks).append(self.figure)
			self.figure = None
		elif tag in MARK_TAGS and self.kind != 'code' and MARK_TAGS[tag] in self.marks:
			self.marks.remove(MARK_TAGS[tag])

	def handle_data(self, data):
		if self.runs is None or self.in_marker:
			# whitespace between blocks, or a marker's or note's number; anything else is lost
			if self.runs is None and not self.in_back and data.strip():
				self.unknown.append(f'“{" ".join(data.split())[:40]}”')
			return
		marks = frozenset(self.marks)
		if self.runs and self.runs[-1][1] == marks:
			self.runs[-1] = (self.runs[-1][0] + data, marks)
		else:
			self.runs.append((data, marks))

	def _open(self, kind, import_note=None):
		self.kind, self.runs, self.marks, self.import_note = kind, [], [], import_note

	def _close(self):
		if self.runs is None:
			return
		kind, runs, import_note = self.kind, self.runs, self.import_note
		self.kind = self.runs = self.import_note = None
		if kind == 'caption':
			if self.figure is not None:
				self.figure['runs'] = runs
		elif kind in ('from', 'to'):
			if self.container and self.container['type'] == 'email':
				self.container[kind] = runs
		elif kind == 'para' and self.note is not None:
			self.note['paras'].append(runs)
		elif kind == 'para' and self.container is not None:
			self.container['paras'].append(runs)
		else:
			block = {'type': 'body' if kind == 'para' else kind, 'runs': runs}
			if import_note and kind == 'para':
				block['note'] = import_note
			self.blocks.append(block)


def parse_html(html: str, strict=False) -> list[dict]:
	"""The blocks of a document's HTML. Anything that isn't one of the format's shapes is
	passed over; with strict, it is raised instead (UnknownContent), naming what it is, so
	that a save never loses what it can't read."""
	parser = _DocParser()
	parser.feed(html)
	parser.close()
	if strict and parser.unknown:
		found = ', '.join(list(dict.fromkeys(parser.unknown))[:5])
		raise UnknownContent(f'The document holds something the book’s file format has no place for: {found}')
	return parser.blocks


# ---------------------------------------------------------------- typography

QUOTE_GAP = '\u202f'  # narrow no-break space
_DOUBLE, _SINGLE = '\u201c\u201d', '\u2018\u2019'
_QUOTES_TOUCHING = re.compile(f'(?<=[{_DOUBLE}])(?=[{_SINGLE}])|(?<=[{_SINGLE}])(?=[{_DOUBLE}])')


def _quote_kind(char):
	return 'double' if char in _DOUBLE else 'single' if char in _SINGLE else None


def space_quotes(runs):
	"""runs with a thin no-break space wherever a single and a double curly quote touch.

	The editor puts one in as such quotes are typed (“‘ becomes “ ‘); this does the same for
	text that came another way, also where the two are in differently formatted runs. Quotes
	already spaced are left as they are, and so are inline code and footnote markers.
	"""
	out = []
	for text, marks in runs:
		if 'code' in marks or 'fnref' in marks:
			out.append((text, marks))
			continue
		text = _QUOTES_TOUCHING.sub(QUOTE_GAP, text)
		if text and out and 'code' not in out[-1][1] and 'fnref' not in out[-1][1] and out[-1][0]:
			before, after = _quote_kind(out[-1][0][-1]), _quote_kind(text[0])
			if before and after and before != after:
				text = QUOTE_GAP + text
		out.append((text, marks))
	return out


# A word that starts with one letter or digit and a hyphen (T-junction, X-ray, e-book, 3-D)
# is never broken at that hyphen: a line ending in "T-" reads badly. The editor keeps such
# words together on screen; the export writes the hyphen as RTF's non-breaking hyphen.
SHORT_PREFIX_HYPHEN = re.compile(r'(?<![\w-])([^\W_])-(?=[^\W_])')


def _escape_text(text: str) -> str:
	"""_escape, with the hyphen of a T-junction made non-breaking."""
	out, done = [], 0
	for match in SHORT_PREFIX_HYPHEN.finditer(text):
		hyphen = match.end(1)
		out.append(_escape(text[done:hyphen]) + '\\_')
		done = hyphen + 1
	return ''.join(out) + _escape(text[done:])


_EDGE_MARKS = frozenset({'b', 'i', 'code'})


def plain_edge_spaces(runs):
	"""runs with the spaces at the edges of bold, italic and inline-code text made plain.

	A space only keeps such a mark where the text on both sides of it has the mark too (the
	space inside an italic phrase). Footnote markers count as plain text.
	"""
	marks_of = lambda i: runs[i][1] if 0 <= i < len(runs) and 'fnref' not in runs[i][1] else frozenset()
	pieces = []
	for k, (text, marks) in enumerate(runs):
		styled = marks & _EDGE_MARKS
		if 'fnref' in marks or not styled:
			pieces.append((text, marks))
		elif not text.strip():
			pieces.append((text, marks - (styled - (marks_of(k - 1) & marks_of(k + 1)))))
		else:
			lead = text[:len(text) - len(text.lstrip())]
			trail = text[len(text.rstrip()):]
			if lead:
				pieces.append((lead, marks - (styled - marks_of(k - 1))))
			pieces.append((text[len(lead):len(text) - len(trail)], marks))
			if trail:
				pieces.append((trail, marks - (styled - marks_of(k + 1))))
	out = []
	for text, marks in pieces:  # join neighbours that now look alike
		if out and out[-1][1] == marks and 'fnref' not in marks:
			out[-1] = (out[-1][0] + text, marks)
		else:
			out.append((text, marks))
	return out


# ---------------------------------------------------------------- blocks -> HTML

def _marker_html(marker, number) -> str:
	marker = htmllib.escape(marker, quote=True)
	return f'<sup class="fnref"><a id="fnref-{marker}" href="#fn-{marker}">{number}</a></sup>'


def footnote_numbers(blocks) -> dict:
	"""Footnote ID -> number, counting markers in the order they appear."""
	numbers = {}
	for block in blocks:
		for runs in _block_runs(block):
			for text, marks in runs:
				if 'fnref' in marks:
					numbers.setdefault(text, len(numbers) + 1)
	return numbers


def _block_runs(block):
	"""Every list of runs in a block that can hold footnote markers."""
	if block['type'] in ('email', 'journal'):
		return block['paras']
	if block['type'] in ('chapter', 'section', 'body', 'figure'):
		return [block['runs']]
	if block['type'] == 'figures':
		return [figure['runs'] for figure in block['figures']]
	return []


def _text_html(text: str) -> str:
	# a no-break space as &nbsp;, as the editor writes it: in the file it would look like a space
	return htmllib.escape(text, quote=False).replace(' ', '&nbsp;')


def _runs_html(runs, numbers=None) -> str:
	out = []
	for text, marks in runs:
		if 'fnref' in marks:
			out.append(_marker_html(text, (numbers or {}).get(text, '?')))
			continue
		piece = _text_html(text).replace('\n', '<br>')
		for mark, tag in (('code', 'code'), ('i', 'em'), ('b', 'strong')):  # bold outermost, as the editor writes it
			if mark in marks:
				piece = f'<{tag}>{piece}</{tag}>'
		out.append(piece)
	return ''.join(out)


def _plain(runs) -> str:
	"""The text of runs, without footnote markers."""
	return ''.join(text for text, marks in runs if 'fnref' not in marks)


def blocks_to_html(blocks: list[dict], base_dir=None, styles=None) -> str:
	"""The reverse of parse_html: blocks as HTML, one per line, in the one form every saved
	file is written in. Each email is tagged with its sender (data-from) for book.css to
	colour it; given base_dir, the documents folder, each row of pictures is given its layout
	for book.css too (see row_widths). Neither is part of the document: both are worked out
	afresh each time."""
	lines = []
	numbers = footnote_numbers(blocks)
	runs_html = lambda runs: _runs_html(runs, numbers)
	if base_dir:
		styles = styles or load_styles()

	def row_layout(block):
		if not base_dir:
			return ''
		widths = row_widths(block['figures'], base_dir, styles)
		columns = ' '.join(f'minmax(0, {width:.4g}fr)' for width in widths)
		total = sum(widths) + styles['blocks']['figure'].get('row_gap_in', 0.25) * (len(widths) - 1)
		return f' style="grid-template-columns: {columns}; width: {total:.4g}in"'

	def figure_html(block):
		src = htmllib.escape(block['src'] or '', quote=True)
		width = f' style="width: {block["width_in"]:g}in"' if block.get('width_in') else ''
		return f'<figure><img src="{src}"{width}><figcaption>{runs_html(block["runs"])}</figcaption></figure>'

	for block in blocks:
		kind = block['type']
		if kind == 'dinkus':
			lines.append('<hr>')
		elif kind == 'code':
			text = ''.join(text for text, _ in block['runs'])
			lines.append(f'<pre><code>{_text_html(text)}</code></pre>')
		elif kind == 'figure':
			lines.append(figure_html(block))
		elif kind == 'figures':
			lines.append(f'<div class="figure-row"{row_layout(block)}>')
			lines += [figure_html(figure) for figure in block['figures']]
			lines.append('</div>')
		elif kind == 'footnotes':
			lines.append('<div class="footnotes">')
			for note in block['notes']:
				ref = htmllib.escape(note['id'], quote=True)
				paras = ''.join(f'<p>{runs_html(runs)}</p>' for runs in note['paras'] or [[]])
				lines.append(
					f'<div class="footnote" id="fn-{ref}"><a class="fnback" href="#fnref-{ref}">{numbers.get(note["id"], "?")}</a>'
					f'<div class="footnote-text">{paras}</div></div>')
			lines.append('</div>')
		elif kind in ('email', 'journal'):
			sender = sender_key(_plain(block['from'])) if kind == 'email' else None
			lines.append(f'<div class="{kind}"' + (f' data-from="{htmllib.escape(sender, quote=True)}">' if kind == 'email' else '>'))
			if kind == 'email':
				lines.append(f'<div class="email-from">{runs_html(block["from"])}</div>')
				lines.append(f'<div class="email-to">{runs_html(block["to"])}</div>')
			lines += [f'<p>{runs_html(runs)}</p>' for runs in block['paras']]
			lines.append('</div>')
		else:
			tag = {'chapter': 'h1', 'section': 'h2', 'body': 'p'}[kind]
			note = f' data-note="{htmllib.escape(block["note"], quote=True)}"' if block.get('note') else ''
			lines.append(f'<{tag}{note}>{runs_html(block["runs"])}</{tag}>')
	return '\n'.join(lines) + '\n'


# ---------------------------------------------------------------- pictures on disk

IMAGE_EXTENSIONS = {'png': '.png', 'jpeg': '.jpg'}


def store_image(folder, stem: str, data: bytes) -> str:
	"""Save a PNG or JPEG into folder under a name based on stem; returns the file name.

	A name already taken by a different picture gets a number added; the same picture
	again reuses the file that is there.
	"""
	info = image_info(data)
	if not info:
		raise ValueError('only PNG and JPEG pictures can be used')
	stem = re.sub(r'[^\w\- ()]+', '-', stem).strip('- ') or 'picture'
	folder = Path(folder)
	folder.mkdir(parents=True, exist_ok=True)
	number = 1
	while True:
		path = folder / f"{stem}{'' if number == 1 else f'-{number}'}{IMAGE_EXTENSIONS[info[0]]}"
		if not path.exists():
			path.write_bytes(data)
			return path.name
		if path.read_bytes() == data:
			return path.name
		number += 1


# ---------------------------------------------------------------- the file on disk

DOC_FORMAT = 1
BOOK_CSS = 'book.css'
_BODY = re.compile(r'<body[^>]*>(.*)</body>', re.DOTALL | re.IGNORECASE)


def body_of(document: str) -> str:
	"""The blocks of a saved file (all of it, for a file with no <body>)."""
	match = _BODY.search(document)
	return (match.group(1) if match else document).strip() + '\n'


def wrap_document(blocks_html: str, fallback_title: str, base_dir=None, styles=None, strict=True) -> str:
	"""The file to save for the editor's blocks. They are read and written afresh, so the file
	is in the one form blocks_to_html writes whatever the editor sent; and anything that can't
	be read is refused (UnknownContent) rather than lost, unless strict is False."""
	return document_html(parse_html(blocks_html, strict), fallback_title, base_dir, styles)


def document_html(blocks: list[dict], fallback_title: str, base_dir=None, styles=None) -> str:
	"""A complete HTML file for a document's blocks, titled after its chapter header if it has
	one. base_dir is the documents folder, where the pictures are (for rows of them)."""
	blocks = blocks or [{'type': 'body', 'runs': []}]  # an empty document is one empty paragraph
	title = next((' '.join(_plain(block['runs']).split()) for block in blocks if block['type'] == 'chapter'), '') or fallback_title
	return (
		'<!DOCTYPE html>\n'
		'<html lang="en">\n'
		'<head>\n'
		'<meta charset="utf-8">\n'
		f'<meta name="generator" content="bookeditor {DOC_FORMAT}">\n'
		f'<title>{htmllib.escape(title)}</title>\n'
		f'<link rel="stylesheet" href="{BOOK_CSS}">\n'
		'</head>\n'
		'<body>\n'
		f'{blocks_to_html(blocks, base_dir, styles)}'
		'</body>\n'
		'</html>\n')


# ---------------------------------------------------------------- blocks -> RTF

def _twips_in(inches):
	return round((inches or 0) * 1440)


def _twips_pt(points):
	return round((points or 0) * 20)


def _escape(text: str) -> str:
	out = []
	for ch in text:
		if ch in '\\{}':
			out.append('\\' + ch)
		elif ch == '\n':
			out.append('\\line ')
		elif ch == '\t':
			out.append('\\tab ')
		elif ord(ch) < 128:
			out.append(ch)
		else:
			# \uN takes a signed 16-bit number; characters beyond that go out as a surrogate pair.
			data = ch.encode('utf-16-le')
			for i in range(0, len(data), 2):
				out.append(f"\\u{int.from_bytes(data[i:i + 2], 'little', signed=True)}?")
	return ''.join(out)


def picture_width(pixels: int, chosen_in, styles) -> float:
	"""How wide a picture is, in inches: as chosen in the editor, or else its own size (at
	96 pixels an inch), and never wider than the text column (or the figure style's
	max_width_in, if it sets a smaller one)."""
	limit = min(column_width(styles), styles['blocks']['figure'].get('max_width_in') or column_width(styles))
	return min(chosen_in or pixels / SCREEN_DPI, limit)


def load_picture(base_dir, src):
	"""(bytes, (kind, width, height)) for a picture in the documents folder, or (None, None)."""
	if not (base_dir and src and IMAGE_SRC_RE.match(src)):
		return None, None
	try:
		data = (Path(base_dir) / src).read_bytes()
	except OSError:
		return None, None
	info = image_info(data)
	return (data, info) if info else (None, None)


def picture_ratio(base_dir, src) -> float:
	"""A picture's width over its height (1 if it can't be read)."""
	_, info = load_picture(base_dir, src)
	return info[1] / info[2] if info and info[2] else 1.0


def row_widths(figures, base_dir, styles) -> list:
	"""The width of each picture in a row, in inches; the same rule the editor lays a row out by.

	If every picture has its own width (set in the editor), those, unless together with the gaps
	between them they would overflow the text column: then all are scaled down in proportion.
	Otherwise the pictures are all made one height and fill the column, so each one's share is
	in proportion to its width over its height.
	"""
	gap = styles['blocks']['figure'].get('row_gap_in', 0.25) * (len(figures) - 1)
	column = column_width(styles)
	chosen = [figure.get('width_in') for figure in figures]
	if all(chosen):
		room = column - gap
		return chosen if sum(chosen) <= room else [width * room / sum(chosen) for width in chosen]
	ratios = [picture_ratio(base_dir, figure.get('src')) for figure in figures]
	return [(column - gap) * ratio / sum(ratios) for ratio in ratios]


IMAGE_SRC_RE = re.compile(r'^images/[\w\- .()]+\.(png|jpe?g)$', re.IGNORECASE)
SCREEN_DPI = 96  # a picture's natural size on screen: 96 pixels to the inch


def image_info(data: bytes):
	"""(kind, width, height) in pixels for a PNG or JPEG, or None for anything else."""
	if data[:8] == b'\x89PNG\r\n\x1a\n' and len(data) >= 24:
		return ('png', *struct.unpack('>II', data[16:24]))
	if data[:2] == b'\xff\xd8':
		i = 2
		while i + 9 < len(data) and data[i] == 0xFF:
			marker = data[i + 1]
			if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):  # a start-of-frame segment
				height, width = struct.unpack('>HH', data[i + 5:i + 9])
				return ('jpeg', width, height)
			i += 2 + struct.unpack('>H', data[i + 2:i + 4])[0]
	return None


def footnote_text(template: str, number) -> str:
	"""A footnote's marker or label from its template in styles.json ("[{n}]" -> "[3]")."""
	return template.replace('{n}', str(number))


class _RtfBuilder:
	def __init__(self, styles, base_dir=None):
		self.base_dir = Path(base_dir) if base_dir else None
		self.styles = styles
		self.blocks = styles['blocks']
		self.fonts = []
		self.colors = []
		self.senders = {sender_key(s['name']): s['color'] for s in load_senders(base_dir)} if base_dir else {}
		self.out = []
		self.space_above = 0  # the space after the paragraph written last, in points
		self.footnotes = {}  # footnote ID -> number, filled in as the markers are written

	def color(self, color):
		"""Index of a #rrggbb colour in the RTF colour table (which counts from 1; 0 is 'automatic')."""
		if color not in self.colors:
			self.colors.append(color)
		return self.colors.index(color) + 1

	def font(self, name):
		if name not in self.fonts:
			self.fonts.append(name)
		return self.fonts.index(name)

	def runs(self, runs, style, typeset=True):
		"""RTF for runs of text. typeset=False is for code, which goes out exactly as written."""
		parts = []
		for text, marks in plain_edge_spaces(space_quotes(runs)) if typeset else runs:
			if 'fnref' in marks:
				parts.append(self.marker(text))
				continue
			codes = ''
			inline_code = self.styles['inline_code']
			if 'b' in marks or ('code' in marks and inline_code.get('bold')):
				codes += '\\b'
			if 'i' in marks:
				# emphasis inside already-italic text goes upright
				codes += '\\i0' if style.get('italic') else '\\i'
			if 'code' in marks:
				codes += f"\\f{self.font(inline_code['font'])}"
			escaped = _escape_text(text) if typeset and 'code' not in marks else _escape(text)
			parts.append(f'{{{codes} {escaped}}}' if codes else escaped)
		return ''.join(parts)

	def marker(self, marker):
		"""A footnote marker, in superscript.

		Plain text rather than a link to the note: the RTF parser behind the importer reads
		link text without its formatting, so a linked marker would not come back as one.
		"""
		number = self.footnotes.setdefault(marker, len(self.footnotes) + 1)
		return f"{{\\super {_escape(footnote_text(self.blocks['footnotes']['marker'], number))}}}"

	def notes(self, block):
		"""The footnotes, on a page of their own under a heading, in the order of their markers.

		Numbered like a list: each number right-aligned at a tab stop just inside a margin
		indent_in wide (a hanging indent), and every line of the note held in past it.
		"""
		style = self.blocks['footnotes']
		notes = sorted(
			((self.footnotes[note['id']], note) for note in block['notes'] if note['id'] in self.footnotes),
			key=lambda pair: pair[0])
		if not notes:
			return
		self.para(
			{**style, 'indent_in': 0}, _escape(style['heading']), before=style.get('space_before'),
			after=style.get('space_after'), bold=style.get('heading_bold'), para_codes='\\pagebb')
		hang = style.get('indent_in') or 0
		number_stop = max(0, _twips_in(hang) - 100)  # a little short of the text
		for number, note in notes:
			label = _escape(footnote_text(style['label'], number))
			if style.get('label_bold'):
				label = f'{{\\b {label}}}'
			paras = note['paras'] or [[]]
			for i, runs in enumerate(paras):
				after = style.get('space_after') if i == len(paras) - 1 else style.get('para_spacing')
				if i == 0:
					self.para(
						{**style, 'first_line_in': -hang}, f'\\tab {label}\\tab ' + self.runs(runs, style),
						after=after, para_codes=f'\\tqr\\tx{number_stop}')
				else:
					self.para(style, self.runs(runs, style), after=after)

	def para(self, style, content, before=0, after=0, font=None, bold=None, para_codes='', char_codes=''):
		# Space between two blocks is the larger of the first one's "after" and the second
		# one's "before", not their sum. RTF adds them, so ask only for the difference.
		before = max(0, (before or 0) - self.space_above)
		self.space_above = after or 0
		self.out.append(f"{self.para_codes(style, before, after, font, bold, para_codes, char_codes)} {content}\\par\n")

	def para_codes(self, style, before, after, font=None, bold=None, para_codes='', char_codes=''):
		"""The codes that start a paragraph."""
		bold = style.get('bold') if bold is None else bold
		codes = ['\\pard']
		if style.get('keep_with_next'):
			codes.append('\\keepn')
		codes.append('\\nowidctlpar')
		for word, value in (
			('fi', _twips_in(style.get('first_line_in'))),
			('li', _twips_in(style.get('indent_in'))),
			('ri', _twips_in(style.get('right_indent_in'))),
			('sb', _twips_pt(before)),
			('sa', _twips_pt(after)),
		):
			if value:
				codes.append(f'\\{word}{value}')
		codes.append(para_codes)
		codes.append('\\sl240\\slmult1')
		if style.get('align') == 'center':
			codes.append('\\qc')
		codes.append(f"\\plain\\f{self.font(font or style['font'])}\\fs{round(style['size'] * 2)}")
		if bold:
			codes.append('\\b')
		if style.get('italic'):
			codes.append('\\i')
		codes.append(char_codes)
		return ''.join(codes)

	def row(self, block):
		"""Pictures side by side: a table without borders, centred and kept on one page. Its first
		row holds the pictures, standing on one bottom edge; its second, their captions."""
		style, body = self.blocks['figure'], self.blocks['body']
		text = {
			'font': body['font'], 'size': body['size'], 'bold': body.get('bold'), 'italic': body.get('italic'),
			'align': 'center'}
		gap = style.get('row_gap_in', 0.25)
		figures = block['figures']
		widths = row_widths(figures, self.base_dir, self.styles)
		captioned = any(any(t.strip() for t, _ in figure['runs']) for figure in figures)
		before = max(0, (style.get('space_before') or 0) - self.space_above)

		def table_row(align):
			edges, x = [], 0
			for width in widths:
				x += _twips_in(width + gap)
				edges.append(f'\\clvert{align}\\cellx{x}')
			return f"\\trowd\\trqc\\trgaph{_twips_in(gap / 2)}\\trkeep{''.join(edges)}\n"
		out = [table_row('alb')]
		picture_after = style.get('caption_gap') if captioned else style.get('space_after')
		for figure, width in zip(figures, widths):
			start = self.para_codes(
				text, before, picture_after, para_codes='\\intbl' + ('\\keepn' if captioned else ''))
			out.append(f"{start} {self.picture(figure['src'], style, width)}\\cell\n")
		out.append('\\row\n')
		if captioned:
			out.append(table_row('alt'))
			for figure in figures:
				start = self.para_codes(text, 0, style.get('space_after'), para_codes='\\intbl')
				out.append(f"{start} {self.runs(figure['runs'], text)}\\cell\n")
			out.append('\\row\n')
		self.out.append(''.join(out))
		self.space_above = style.get('space_after') or 0

	def shading(self, style):
		"""Paragraph and character codes for a box on its own background (journals, code).

		Done as for emails: a border in the background's colour round every paragraph, with
		the box's padding as the gap, and the paragraph shaded. Word joins them into one box.
		"""
		if not style.get('background'):
			return {}
		ink = self.color(style['background'])
		gap = _twips_pt(style.get('box_padding'))
		box = ''.join(f'\\brdr{side}\\brdrs\\brdrw20\\brsp{gap}\\brdrcf{ink}' for side in 'tlbr')
		codes = {'para_codes': f'{box}\\cbpat{ink}'}
		if style.get('color'):
			codes['char_codes'] = f"\\cf{self.color(style['color'])}"
		return codes

	def container(self, style, paras, first_before, **extra):
		"""Paragraphs of an email or journal: spaced apart, with the block's own space at the ends."""
		for i, runs in enumerate(paras):
			last = i == len(paras) - 1
			self.para(
				style, self.runs(runs, style),
				before=first_before if i == 0 else 0,
				after=style.get('space_after') if last else style.get('para_spacing'), **extra)

	def email(self, block, style):
		"""A box in the sender's colour, with From/To on a band of that colour across the top.

		RTF has no boxes as such: each paragraph gets the same border on all four sides, and
		word processors that honour paragraph borders (Word does) join neighbours into one box.
		"""
		sender = sender_key(''.join(text for text, _ in block['from']))
		color = self.senders.get(sender) or style.get('default_color') or '#000000'
		ink, paper = self.color(color), self.color(text_color_on(color))
		width, gap = _twips_pt(style.get('border_width', 1)), _twips_pt(style.get('box_padding'))
		box = ''.join(f'\\brdr{side}\\brdrs\\brdrw{width}\\brsp{gap}\\brdrcf{ink}' for side in 'tlbr')
		band = dict(
			font=style.get('header_font'), bold=style.get('header_bold'),
			para_codes=f'{box}\\cbpat{ink}', char_codes=f'\\cf{paper}')
		header = (
			_escape(style['from_label']) + self.runs(block['from'], style)
			+ _escape(style['to_label']) + self.runs(block['to'], style))
		self.para(style, header, before=style.get('space_before'), **band)
		self.container(style, block['paras'], first_before=0, para_codes=box)

	def picture(self, src, style, chosen_in=None):
		"""The RTF for an embedded picture, at the width chosen for it (see picture_width)."""
		data = None
		if self.base_dir and src and IMAGE_SRC_RE.match(src):
			try:
				data = (self.base_dir / src).read_bytes()
			except OSError:
				pass
		info = data and image_info(data)
		if not info:
			return _escape(f'[missing picture: {src}]')
		kind, width, height = info
		width_in = picture_width(width, chosen_in, self.styles)
		height_in = width_in * height / width
		digits = data.hex()
		lines = '\n'.join(digits[i:i + 128] for i in range(0, len(digits), 128))
		return (
			f'{{\\pict\\{kind}blip\\picw{width}\\pich{height}'
			f'\\picwgoal{_twips_in(width_in)}\\pichgoal{_twips_in(height_in)}\n{lines}}}')

	def figure(self, block):
		style, body = self.blocks['figure'], self.blocks['body']
		# centred, in the body's font; the picture may use the whole column, the caption is held in
		text = {
			'font': body['font'], 'size': body['size'], 'bold': body.get('bold'), 'italic': body.get('italic'),
			'align': 'center', 'indent_in': style.get('indent_in'), 'right_indent_in': style.get('indent_in')}
		captioned = any(t.strip() for t, _ in block['runs'])
		self.para(
			{**text, 'indent_in': 0, 'right_indent_in': 0, 'keep_with_next': captioned},
			self.picture(block['src'], style, block.get('width_in')),
			before=style.get('space_before'), after=style.get('caption_gap') if captioned else style.get('space_after'))
		if captioned:
			self.para(text, self.runs(block['runs'], text), after=style.get('space_after'))

	def block(self, block):
		kind = block['type']
		if kind == 'figure':
			return self.figure(block)
		if kind == 'figures':
			return self.row(block)
		if kind == 'footnotes':
			return self.notes(block)
		style = self.blocks[kind]
		before, after = style.get('space_before'), style.get('space_after')
		if kind == 'dinkus':
			symbol = self.font(style.get('symbol_font') or style['font'])
			content = ''.join(c if c == ' ' else f'{{\\f{symbol} {_escape(c)}}}' for c in style['text'])
			self.para(style, content, before, after)
		elif kind == 'email':
			self.email(block, style)
		elif kind == 'journal':
			self.container(style, block['paras'], first_before=before, **self.shading(style))
		elif kind == 'code':
			self.para(style, self.runs(block['runs'], style, typeset=False), before, after, **self.shading(style))
		else:
			self.para(style, self.runs(block['runs'], style), before, after)

	def document(self, blocks):
		for block in blocks:
			self.block(block)
		fonts = ''.join(f'{{\\f{i}\\fnil\\fcharset0 {name};}}' for i, name in enumerate(self.fonts))
		colors = ''.join(
			f'\\red{int(c[1:3], 16)}\\green{int(c[3:5], 16)}\\blue{int(c[5:7], 16)};' for c in self.colors)
		page = self.styles['page']
		margin = _twips_in(page['margin_in'])
		return (
			'{\\rtf1\\ansi\\ansicpg1252\\deff0\\deflang1033'
			f'{{\\fonttbl{fonts}}}\n'
			+ (f'{{\\colortbl ;{colors}}}\n' if colors else '') +
			'{\\*\\generator bookeditor;}\\viewkind4\\uc1\n'
			f"\\paperw{_twips_in(page['width_in'])}\\paperh{_twips_in(page['height_in'])}"
			f'\\margl{margin}\\margr{margin}\\margt{margin}\\margb{margin}\n'
			+ ''.join(self.out) + '}\n')


def to_rtf(blocks: list[dict], styles=None, base_dir=None) -> str:
	"""base_dir is the folder the document lives in; pictures are found relative to it."""
	return _RtfBuilder(styles or load_styles(), base_dir).document(blocks)


def html_to_rtf(html: str, styles=None, base_dir=None) -> str:
	return to_rtf(parse_html(html), styles, base_dir)


# ---------------------------------------------------------------- blocks -> DOCX
#
# Word's .docx, for Google Docs, which turns one into a Doc more faithfully than any other
# format it reads (fonts, indents, borders, shading, pictures). The same blocks and layout
# rules as the RTF export, written as WordprocessingML. Each box (email, journal, code,
# picture) is kept on one page where it fits: its paragraphs keep with the next and aren't
# split, and Word and Docs let a box longer than a page run on regardless.

_W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
_R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_WP = 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing'
_A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
_PIC = 'http://schemas.openxmlformats.org/drawingml/2006/picture'
_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
EMU_PER_INCH = 914400
DOCX_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


def _x(text: str) -> str:
	"""Text for XML: escaped, without the control characters XML doesn't allow."""
	return htmllib.escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', text), quote=True)


def _hex(color: str) -> str:
	return color.lstrip('#').upper()


class _DocxBuilder:
	def __init__(self, styles, base_dir=None):
		self.base_dir = Path(base_dir) if base_dir else None
		self.styles = styles
		self.blocks = styles['blocks']
		self.senders = {sender_key(s['name']): s['color'] for s in load_senders(base_dir)} if base_dir else {}
		self.out = []
		self.space_above = 0  # the space after the paragraph written last, in points
		self.footnotes = {}  # footnote ID -> number, filled in as the markers are written
		self.media = []  # (file name, bytes) of the pictures

	# -- text

	def text(self, text, keep_hyphens=False):
		"""A run's content: text, line breaks, tabs, and the T-junction hyphens made non-breaking."""
		nobreak = set() if keep_hyphens else {m.end(1) for m in SHORT_PREFIX_HYPHEN.finditer(text)}
		out, pending = [], []

		def flush():
			if pending:
				out.append(f'<w:t xml:space="preserve">{_x("".join(pending))}</w:t>')
				pending.clear()
		for i, char in enumerate(text):
			if char in '\n\t' or i in nobreak:
				flush()
				out.append({'\n': '<w:br/>', '\t': '<w:tab/>'}.get(char, '<w:noBreakHyphen/>'))
			else:
				pending.append(char)
		flush()
		return ''.join(out)

	def run(self, content, font, size, bold=False, italic=False, color=None, superscript=False):
		props = [f'<w:rFonts w:ascii="{_x(font)}" w:hAnsi="{_x(font)}" w:cs="{_x(font)}" w:eastAsia="{_x(font)}"/>']
		if bold:
			props.append('<w:b/><w:bCs/>')
		if italic:
			props.append('<w:i/><w:iCs/>')
		if color:
			props.append(f'<w:color w:val="{_hex(color)}"/>')
		props.append(f'<w:sz w:val="{round(size * 2)}"/><w:szCs w:val="{round(size * 2)}"/>')
		if superscript:
			props.append('<w:vertAlign w:val="superscript"/>')
		return f'<w:r><w:rPr>{"".join(props)}</w:rPr>{content}</w:r>'

	def runs(self, runs, style, typeset=True, font=None, bold=None, color=None):
		"""Runs of text. typeset=False is for code, which goes out exactly as written."""
		font = font or style['font']
		bold = style.get('bold') if bold is None else bold
		color = color or style.get('color')
		inline_code = self.styles['inline_code']
		out = []
		for text, marks in plain_edge_spaces(space_quotes(runs)) if typeset else runs:
			if 'fnref' in marks:
				number = self.footnotes.setdefault(text, len(self.footnotes) + 1)
				marker = footnote_text(self.blocks['footnotes']['marker'], number)
				out.append(self.run(self.text(marker, True), font, style['size'], bold, style.get('italic'), color, True))
				continue
			code = 'code' in marks
			out.append(self.run(
				self.text(text, keep_hyphens=code or not typeset),
				inline_code['font'] if code else font, style['size'],
				bold=bold or 'b' in marks or (code and inline_code.get('bold')),
				italic=bool(style.get('italic')) != ('i' in marks),  # emphasis inside italic text goes upright
				color=color))
		return ''.join(out)

	# -- paragraphs

	def para(self, style, content, before=0, after=0, **options):
		# Space between two blocks is the larger of the first one's "after" and the second
		# one's "before", not their sum. Word adds them, so ask only for the difference.
		before = max(0, (before or 0) - self.space_above)
		self.space_above = after or 0
		self.out.append(self.paragraph(style, content, before, after, **options))

	def paragraph(self, style, content, before=0, after=0, keep_next=None, keep_lines=False, page_break=False,
			borders='', fill=None, tabs='', first_line=None):
		"""A <w:p>, with its spacing as given."""
		props = []  # in the order the format requires
		if style.get('keep_with_next') if keep_next is None else keep_next:
			props.append('<w:keepNext/>')
		if keep_lines:
			props.append('<w:keepLines/>')
		if page_break:
			props.append('<w:pageBreakBefore/>')
		props.append(borders)
		if fill:
			props.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{_hex(fill)}"/>')
		props.append(tabs)
		props.append(f'<w:spacing w:before="{_twips_pt(before)}" w:after="{_twips_pt(after)}" w:line="240" w:lineRule="auto"/>')
		first = style.get('first_line_in') if first_line is None else first_line
		indent = f'w:left="{_twips_in(style.get("indent_in"))}" w:right="{_twips_in(style.get("right_indent_in"))}"'
		if first:
			indent += f' w:hanging="{_twips_in(-first)}"' if first < 0 else f' w:firstLine="{_twips_in(first)}"'
		props.append(f'<w:ind {indent}/>')
		if style.get('align') == 'center':
			props.append('<w:jc w:val="center"/>')
		return f'<w:p><w:pPr>{"".join(props)}</w:pPr>{content}</w:p>'

	def row(self, block):
		"""Pictures side by side: a table without borders, centred and kept on one page (as Google
		Docs itself does it). Its first row holds the pictures, standing on one bottom edge; its
		second, their captions, starting on one line."""
		style, body = self.blocks['figure'], self.blocks['body']
		text = {
			'font': body['font'], 'size': body['size'], 'bold': body.get('bold'), 'italic': body.get('italic'),
			'align': 'center'}
		gap = style.get('row_gap_in', 0.25)
		figures = block['figures']
		widths = row_widths(figures, self.base_dir, self.styles)
		captioned = any(any(t.strip() for t, _ in figure['runs']) for figure in figures)
		before = max(0, (style.get('space_before') or 0) - self.space_above)

		def cell(width, align, content):
			return (
				f'<w:tc><w:tcPr><w:tcW w:w="{_twips_in(width + gap)}" w:type="dxa"/>'
				f'<w:vAlign w:val="{align}"/></w:tcPr>{content}</w:tc>')
		pictures = ''.join(
			cell(width, 'bottom', self.paragraph(
				text, self.picture(figure['src'], style, text, width), before,
				style.get('caption_gap') if captioned else style.get('space_after'),
				keep_next=captioned, keep_lines=True, first_line=0))
			for figure, width in zip(figures, widths))
		rows = f'<w:tr><w:trPr><w:cantSplit/></w:trPr>{pictures}</w:tr>'
		if captioned:
			captions = ''.join(
				cell(width, 'top', self.paragraph(text, self.runs(figure['runs'], text), 0, style.get('space_after'), first_line=0))
				for figure, width in zip(figures, widths))
			rows += f'<w:tr><w:trPr><w:cantSplit/></w:trPr>{captions}</w:tr>'
		none = ''.join(f'<w:{side} w:val="nil"/>' for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'))
		half = _twips_in(gap / 2)
		grid = ''.join(f'<w:gridCol w:w="{_twips_in(width + gap)}"/>' for width in widths)
		self.out.append(
			f'<w:tbl><w:tblPr><w:tblW w:w="{sum(_twips_in(w + gap) for w in widths)}" w:type="dxa"/>'
			f'<w:jc w:val="center"/><w:tblBorders>{none}</w:tblBorders><w:tblLayout w:type="fixed"/>'
			f'<w:tblCellMar><w:left w:w="{half}" w:type="dxa"/><w:right w:w="{half}" w:type="dxa"/></w:tblCellMar>'
			f'</w:tblPr><w:tblGrid>{grid}</w:tblGrid>{rows}</w:tbl>')
		self.space_above = style.get('space_after') or 0

	@staticmethod
	def box(color, width_pt, gap_pt):
		"""The same border on all four sides: Word and Docs join neighbours that share it into one box."""
		size, gap = max(2, round((width_pt or 0) * 8)), min(31, round(gap_pt or 0))
		sides = ''.join(
			f'<w:{side} w:val="single" w:sz="{size}" w:space="{gap}" w:color="{_hex(color)}"/>'
			for side in ('top', 'left', 'bottom', 'right'))
		return f'<w:pBdr>{sides}</w:pBdr>'

	def shading(self, style):
		"""A box on its own background (journals, code), as for emails: border and fill in its colour."""
		if not style.get('background'):
			return {}
		return {'borders': self.box(style['background'], 0.75, style.get('box_padding')), 'fill': style['background']}

	def container(self, style, paras, first_before, **extra):
		"""Paragraphs of an email or journal, kept together on one page if they fit."""
		for i, runs in enumerate(paras):
			last = i == len(paras) - 1
			self.para(
				style, self.runs(runs, style), before=first_before if i == 0 else 0,
				after=style.get('space_after') if last else style.get('para_spacing'),
				keep_next=not last, keep_lines=True, **extra)

	def email(self, block, style):
		sender = sender_key(''.join(text for text, _ in block['from']))
		color = self.senders.get(sender) or style.get('default_color') or '#000000'
		paper = text_color_on(color)
		borders = self.box(color, style.get('border_width', 1), style.get('box_padding'))
		font, bold = style.get('header_font') or style['font'], style.get('header_bold')
		label = lambda text: self.run(self.text(text, True), font, style['size'], bold, False, paper)
		header = (
			label(style['from_label']) + self.runs(block['from'], style, font=font, bold=bold, color=paper)
			+ label(style['to_label']) + self.runs(block['to'], style, font=font, bold=bold, color=paper))
		self.para(
			{**style, 'italic': False}, header, before=style.get('space_before'),
			keep_next=True, keep_lines=True, borders=borders, fill=color)
		self.container(style, block['paras'], first_before=0, borders=borders)

	def picture(self, src, style, text_style, chosen_in=None):
		data = None
		if self.base_dir and src and IMAGE_SRC_RE.match(src):
			try:
				data = (self.base_dir / src).read_bytes()
			except OSError:
				pass
		info = data and image_info(data)
		if not info:
			return self.run(self.text(f'[missing picture: {src}]', True), text_style['font'], text_style['size'])
		kind, width, height = info
		width_in = picture_width(width, chosen_in, self.styles)
		height_in = width_in * height / width
		n = len(self.media) + 1
		name = f'image{n}.{"png" if kind == "png" else "jpeg"}'
		self.media.append((name, data))
		cx, cy = round(width_in * EMU_PER_INCH), round(height_in * EMU_PER_INCH)
		return (
			f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
			f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="Picture {n}"/>'
			f'<a:graphic xmlns:a="{_A}"><a:graphicData uri="{_PIC}"><pic:pic xmlns:pic="{_PIC}">'
			f'<pic:nvPicPr><pic:cNvPr id="{n}" name="{name}"/><pic:cNvPicPr/></pic:nvPicPr>'
			f'<pic:blipFill><a:blip r:embed="rIdImage{n}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
			f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
			f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
			f'</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')

	def figure(self, block):
		style, body = self.blocks['figure'], self.blocks['body']
		text = {
			'font': body['font'], 'size': body['size'], 'bold': body.get('bold'), 'italic': body.get('italic'),
			'align': 'center', 'indent_in': style.get('indent_in'), 'right_indent_in': style.get('indent_in')}
		captioned = any(t.strip() for t, _ in block['runs'])
		self.para(
			{**text, 'indent_in': 0, 'right_indent_in': 0},
			self.picture(block['src'], style, text, block.get('width_in')), before=style.get('space_before'),
			after=style.get('caption_gap') if captioned else style.get('space_after'),
			keep_next=captioned, keep_lines=True, first_line=0)
		if captioned:
			self.para(text, self.runs(block['runs'], text), after=style.get('space_after'), first_line=0)

	def notes(self, block):
		"""The footnotes on a page of their own, numbered like a list (see _RtfBuilder.notes)."""
		style = self.blocks['footnotes']
		notes = sorted(
			((self.footnotes[note['id']], note) for note in block['notes'] if note['id'] in self.footnotes),
			key=lambda pair: pair[0])
		if not notes:
			return
		heading = self.run(self.text(style['heading'], True), style['font'], style['size'], style.get('heading_bold'))
		self.para(
			{**style, 'indent_in': 0}, heading, before=style.get('space_before'),
			after=style.get('space_after'), keep_next=True, page_break=True)
		hang = style.get('indent_in') or 0
		tabs = f'<w:tabs><w:tab w:val="right" w:pos="{max(0, _twips_in(hang) - 100)}"/></w:tabs>'
		for number, note in notes:
			tab = self.run('<w:tab/>', style['font'], style['size'])
			label = self.run(
				self.text(footnote_text(style['label'], number), True), style['font'], style['size'], style.get('label_bold'))
			paras = note['paras'] or [[]]
			for i, runs in enumerate(paras):
				last = i == len(paras) - 1
				after = style.get('space_after') if last else style.get('para_spacing')
				if i == 0:
					self.para(
						style, tab + label + tab + self.runs(runs, style), after=after,
						keep_next=not last, tabs=tabs, first_line=-hang)
				else:
					self.para(style, self.runs(runs, style), after=after, keep_next=not last, first_line=0)

	def block(self, block):
		kind = block['type']
		if kind == 'figure':
			return self.figure(block)
		if kind == 'figures':
			return self.row(block)
		if kind == 'footnotes':
			return self.notes(block)
		style = self.blocks[kind]
		before, after = style.get('space_before'), style.get('space_after')
		if kind == 'dinkus':
			symbol = style.get('symbol_font') or style['font']
			content = ''.join(
				self.run(self.text(c, True), style['font'] if c == ' ' else symbol, style['size']) for c in style['text'])
			self.para(style, content, before, after)
		elif kind == 'email':
			self.email(block, style)
		elif kind == 'journal':
			self.container(style, block['paras'], first_before=before, **self.shading(style))
		elif kind == 'code':
			self.para(
				style, self.runs(block['runs'], style, typeset=False), before, after,
				keep_lines=True, **self.shading(style))
		else:
			self.para(style, self.runs(block['runs'], style), before, after)

	def document(self, blocks) -> bytes:
		for block in blocks:
			self.block(block)
		if self.out and self.out[-1].startswith('<w:tbl>'):
			self.out.append('<w:p/>')  # Word wants a paragraph, not a table, last
		page, body = self.styles['page'], self.blocks['body']
		margin = _twips_in(page['margin_in'])
		section = (
			f'<w:sectPr><w:pgSz w:w="{_twips_in(page["width_in"])}" w:h="{_twips_in(page["height_in"])}"/>'
			f'<w:pgMar w:top="{margin}" w:right="{margin}" w:bottom="{margin}" w:left="{margin}" '
			f'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>')
		xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
		document = (
			f'{xml}<w:document xmlns:w="{_W}" xmlns:r="{_R}" xmlns:wp="{_WP}"><w:body>'
			+ ''.join(self.out) + section + '</w:body></w:document>')
		font = _x(body['font'])
		styles = (
			f'{xml}<w:styles xmlns:w="{_W}"><w:docDefaults><w:rPrDefault><w:rPr>'
			f'<w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}" w:eastAsia="{font}"/>'
			f'<w:sz w:val="{round(body["size"] * 2)}"/><w:szCs w:val="{round(body["size"] * 2)}"/><w:lang w:val="en-US"/>'
			f'</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/>'
			f'</w:pPr></w:pPrDefault></w:docDefaults>'
			f'<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style></w:styles>')
		relations = (
			f'{xml}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
			f'<Relationship Id="rIdStyles" Type="{_REL}/styles" Target="styles.xml"/>'
			+ ''.join(
				f'<Relationship Id="rIdImage{n}" Type="{_REL}/image" Target="media/{name}"/>'
				for n, (name, _) in enumerate(self.media, 1))
			+ '</Relationships>')
		content_types = (
			f'{xml}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
			'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
			'<Default Extension="xml" ContentType="application/xml"/>'
			'<Default Extension="png" ContentType="image/png"/>'
			'<Default Extension="jpeg" ContentType="image/jpeg"/>'
			'<Override PartName="/word/document.xml" '
			'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
			'<Override PartName="/word/styles.xml" '
			'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
			'</Types>')
		package = (
			f'{xml}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
			f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="word/document.xml"/></Relationships>')
		buffer = io.BytesIO()
		with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as docx:
			docx.writestr('[Content_Types].xml', content_types)
			docx.writestr('_rels/.rels', package)
			docx.writestr('word/document.xml', document)
			docx.writestr('word/styles.xml', styles)
			docx.writestr('word/_rels/document.xml.rels', relations)
			for name, data in self.media:
				docx.writestr(f'word/media/{name}', data)
		return buffer.getvalue()


def to_docx(blocks: list[dict], styles=None, base_dir=None) -> bytes:
	"""base_dir is the folder the document lives in; pictures are found relative to it."""
	return _DocxBuilder(styles or load_styles(), base_dir).document(blocks)


def html_to_docx(html: str, styles=None, base_dir=None) -> bytes:
	return to_docx(parse_html(html), styles, base_dir)


# ---------------------------------------------------------------- styles -> CSS

def _generic(font):
	lowered = font.lower()
	if 'mono' in lowered or 'courier' in lowered:
		return 'monospace'
	return 'sans-serif' if 'sans' in lowered else 'serif'


def _family(font):
	return f'"{font}", {_generic(font)}'


def _css_text(style, font=None, bold=None):
	bold = style.get('bold') if bold is None else bold
	return (
		f"font-family: {_family(font or style['font'])}; font-size: {style['size']}pt; "
		f"font-weight: {'bold' if bold else 'normal'}; font-style: {'italic' if style.get('italic') else 'normal'}; "
		f"text-align: {style.get('align', 'left')}; ")


def _css_box(style):
	# Space above and below is margin, so that where two blocks meet the browser keeps only
	# the larger of the two (margins collapse). The RTF export does the same sum by hand.
	return (
		f"margin: {style.get('space_before', 0)}pt 0 {style.get('space_after', 0)}pt; "
		f"padding-left: {style.get('indent_in', 0)}in; text-indent: {style.get('first_line_in', 0)}in; ")


def _css_shaded(style):
	"""A box on its own background: held in from both margins, with room inside (see styles.json)."""
	return (
		f"margin: {style.get('space_before', 0)}pt {style.get('right_indent_in', 0)}in "
		f"{style.get('space_after', 0)}pt {style.get('indent_in', 0)}in; "
		f"padding: {style.get('box_padding', 0)}pt; text-indent: 0; "
		f"background: {style.get('background', 'transparent')}; color: {style.get('color', 'inherit')}; ")


def _css_string(text):
	return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'


def column_width(styles) -> float:
	"""The width of the text column in inches: the page less its margins."""
	page = styles['page']
	return page['width_in'] - 2 * page['margin_in']


def to_css(styles=None, root='.ProseMirror', chrome=True) -> str:
	"""The look of every block type, as CSS.

	root is the element holding the blocks: the editor's text area, or <body> for book.css.
	chrome adds the rules for the editor's own page and toolbar.
	"""
	styles = styles or load_styles()
	b = styles['blocks']
	rules = [f".page {{ width: {column_width(styles)}in; padding: {styles['page']['margin_in']}in; }}"] if chrome else []
	for selector, kind in (('h1', 'chapter'), ('h2', 'section'), ('> p', 'body'), ('hr', 'dinkus')):
		rules.append(f'{root} {selector} {{ {_css_text(b[kind])}{_css_box(b[kind])}}}')
	rules.append(f"{root} hr::before {{ content: {_css_string(b['dinkus']['text'])}; }}")
	rules.append(f"{root} h2 em {{ font-style: {'normal' if b['section'].get('italic') else 'italic'}; }}")
	inline_code = styles['inline_code']
	inline_code_css = f"font-family: {_family(inline_code['font'])}; font-weight: {'bold' if inline_code.get('bold') else 'inherit'};"
	rules.append(f"{root} :not(pre) > code {{ {inline_code_css} }}")
	s = b['journal']
	rules.append(f'{root} div.journal {{ {_css_text(s)}{_css_shaded(s)}}}')
	rules.append(f"{root} pre {{ {_css_text(b['code'])}{_css_shaded(b['code'])}}}")
	rules.append(f"{root} div.journal > p {{ margin-bottom: {s.get('para_spacing', 0)}pt; }}")
	rules.append(f'{root} div.journal > p:last-child {{ margin-bottom: 0; }}')
	# An email is a box in the sender's colour. The editor sets --sender and --sender-text on
	# each email from its From line; without them the default colour applies.
	e = b['email']
	pad = f"{e.get('box_padding', 0)}pt"
	default = e.get('default_color', '#000000')
	sender, sender_text = f'var(--sender, {default})', f'var(--sender-text, {text_color_on(default)})'
	rules.append(
		f"{root} div.email {{ {_css_text(e)}text-indent: 0; "
		f"margin: {e.get('space_before', 0)}pt {e.get('right_indent_in', 0)}in {e.get('space_after', 0)}pt {e.get('indent_in', 0)}in; "
		f"border: {e.get('border_width', 1)}pt solid {sender}; padding-bottom: {pad}; }}")
	rules.append(f"{root} div.email > p {{ margin: 0 {pad} {e.get('para_spacing', 0)}pt; }}")
	rules.append(f'{root} div.email > .email-to + p {{ margin-top: {pad}; }}')
	rules.append(f'{root} div.email > p:last-child {{ margin-bottom: 0; }}')
	rules.append(
		f"{root} .email-from, {root} .email-to {{ {_css_text(e, e.get('header_font'), e.get('header_bold'))}"
		f"background: {sender}; color: {sender_text}; padding: 3pt {pad}; }}")
	# From and To sit side by side as one band: two columns, with the paragraphs below spanning both
	rules.append(f'{root} div.email {{ display: grid; grid-template-columns: auto 1fr; }}')
	rules.append(f'{root} div.email > p {{ grid-column: 1 / -1; }}')
	# a sliver of room after From, so the To band can't cover the cursor at the end of it
	rules.append(f'{root} .email-from {{ padding-right: 2px; }}')
	rules.append(f'{root} .email-to {{ padding-left: 0; }}')
	rules.append(f"{root} .email-from::before {{ content: {_css_string(e['from_label'])}; }}")
	rules.append(f"{root} .email-to::before {{ content: {_css_string(e['to_label'])}; }}")
	f, body = b['figure'], b['body']
	rules.append(
		f"{root} figure {{ {_css_text({**body, 'align': 'center'})}"
		f"margin: {f.get('space_before', 0)}pt 0 {f.get('space_after', 0)}pt; padding: 0; text-indent: 0; }}")
	# a picture may be as wide as the column (or max_width_in); its caption is held in from both sides
	cap = f"min(100%, {f['max_width_in']}in)" if f.get('max_width_in') else '100%'
	rules.append(f"{root} figure img {{ max-width: {cap}; }}")
	if chrome:  # in the editor the limit goes on the frame the picture fills, which carries its resize handle
		rules.append(f".ProseMirror .figure-frame {{ max-width: {cap}; }}")
		rules.append(".ProseMirror figure img { max-width: 100%; }")
	rules.append(f"{root} figcaption {{ padding: {f.get('caption_gap', 0)}pt {f.get('indent_in', 0)}in 0; }}")
	# pictures side by side: each its own width, all shrunk together if the row would overflow
	rules.append(
		f"{root} div.figure-row {{ --row-gap: {f.get('row_gap_in', 0.25)}in; display: grid; "
		"grid-auto-flow: column; grid-template-rows: auto auto; align-items: end; "
		"column-gap: var(--row-gap); max-width: 100%; "
		f"margin: {f.get('space_before', 0)}pt auto {f.get('space_after', 0)}pt; }}")
	# Two lines: the pictures, standing on one bottom edge, and under them their captions, starting
	# on one line. Each figure's picture and caption are a column; the columns' widths come from
	# style="grid-template-columns: …" on the row (see blocks_to_html, and layOutRow in the editor).
	rules.append(f"{root} div.figure-row > figure {{ display: contents; }}")
	rules.append(f"{root} div.figure-row img {{ width: 100% !important; max-width: 100%; }}")
	rules.append(
		f"{root} div.figure-row figcaption {{ align-self: start; padding-left: 0; padding-right: 0; "
		"contain: inline-size; }")
	# Footnotes. The files hold only the numbers; any brackets around them come from the
	# templates in styles.json. A short rule at the left sets the notes off from the text, as
	# in a printed book; printed, they also start a new page. They are numbered like a list
	# (an <ol>): the number right-aligned in the left margin.
	n = b['footnotes']
	marker_before, _, marker_after = n['marker'].partition('{n}')
	label_before, _, label_after = n['label'].partition('{n}')
	rules.append(f"{root} sup.fnref {{ line-height: 0; text-indent: 0; }}")
	rules.append(f"{root} sup.fnref a, {root} a.fnback {{ color: inherit; text-decoration: none; }}")
	rules.append(f"{root} sup.fnref a::before {{ content: {_css_string(marker_before)}; }}")
	rules.append(f"{root} sup.fnref a::after {{ content: {_css_string(marker_after)}; }}")
	rules.append(
		f"{root} div.footnotes {{ {_css_text(n)}text-indent: 0; margin: 24pt 0 0; padding-top: 14pt; "
		f"background: linear-gradient(#000, #000) no-repeat left top / {n.get('rule_width_in', 1.5)}in 0.75pt; }}")
	rules.append(
		f"{root} div.footnotes::before {{ content: {_css_string(n['heading'])}; display: block; "
		f"font-weight: {'bold' if n.get('heading_bold') else 'normal'}; margin-bottom: {n.get('space_after', 0)}pt; }}")
	hang = n.get('indent_in', 0)
	rules.append(
		f"{root} div.footnote {{ position: relative; padding-left: {hang}in; margin-bottom: {n.get('space_after', 0)}pt; }}")
	rules.append(
		f"{root} a.fnback {{ position: absolute; left: 0; width: {hang}in; padding-right: 0.4em; box-sizing: border-box; "
		f"text-align: right; font-weight: {'bold' if n.get('label_bold') else 'inherit'}; }}")
	rules.append(f"{root} a.fnback::before {{ content: {_css_string(label_before)}; }}")
	rules.append(f"{root} a.fnback::after {{ content: {_css_string(label_after)}; }}")
	rules.append(f"{root} .footnote-text > p {{ margin: 0 0 {n.get('para_spacing', 0)}pt; text-indent: 0; }}")
	rules.append(f"{root} .footnote-text > p:last-child {{ margin-bottom: 0; }}")
	if not chrome:
		return '\n'.join(rules) + '\n'
	# toolbar buttons are drawn in the font of the thing they produce
	for kind in ('body', 'chapter', 'section', 'email', 'journal', 'code'):
		s = b[kind]
		rules.append(
			f".toolbar [data-block=\"{kind}\"] {{ font-family: {_family(s['font'])}; "
			f"font-weight: {'bold' if s.get('bold') else 'normal'}; font-style: {'italic' if s.get('italic') else 'normal'}; }}")
	rules.append(f".toolbar [data-mark=\"bold\"], .toolbar [data-mark=\"italic\"] {{ font-family: {_family(b['body']['font'])}; }}")
	rules.append(f".toolbar [data-mark=\"code\"] {{ {inline_code_css} }}")
	return '\n'.join(rules) + '\n'


# What the editor's own stylesheet does for its text area, restated for a bare <body>.
_BOOK_CSS_BASE = """\
/* Written by the book editor from styles.json and senders.json. Edits here are overwritten. */
html { background: #e9e7e2; }
body {
	box-sizing: content-box; width: %(width)sin; margin: 24px auto; padding: %(margin)sin;
	background: #fff; color: #000; line-height: normal; font-variant-ligatures: none;
	box-shadow: 0 1px 4px rgb(0 0 0 / 18%%);
}
body p, body h1, body h2, body pre, body hr, body figure { margin: 0; padding: 0; }
body p, body h1, body h2, body pre, body figcaption, body .email-from, body .email-to { white-space: pre-wrap; overflow-wrap: break-word; }
body hr { border: 0; height: auto; }
body pre code { font: inherit; }
body :not(pre) > code { font-size: inherit; }
body figure img { display: block; margin: 0 auto; height: auto; }
body figcaption:empty { display: none; }
body div.journal > p { text-indent: 0; }
@media print {
	html { background: none; }
	body { width: auto; margin: 0; padding: 0; box-shadow: none; }
}
"""


def book_css(senders=(), styles=None) -> str:
	"""The stylesheet saved next to the chapters, for reading them in a browser."""
	styles = styles or load_styles()
	rules = [
		f"body div.email[data-from={_css_string(sender_key(s['name']))}] "
		f"{{ --sender: {s['color']}; --sender-text: {text_color_on(s['color'])}; }}"
		for s in senders]
	return (
		_BOOK_CSS_BASE % {'width': column_width(styles), 'margin': styles['page']['margin_in']}
		+ to_css(styles, root='body', chrome=False) + '\n'.join(rules) + ('\n' if rules else '')
		# last, so it wins over the screen rules for the footnotes above
		+ '@media print { body div.footnotes { margin-top: 0; break-before: page; } }\n')


# ---------------------------------------------------------------- printable page
#
# The document as one page that stands alone, for printing or saving as PDF: book.css (the
# same look the editor has, from styles.json), the fonts and pictures inside it, and print
# rules for the page size, margins and page breaks.

FONTS_DIR = Path(__file__).parent / 'vendor' / 'fonts'
_FONT_URL = re.compile(r'url\("/fonts/([\w.\-]+)"\)')
_IMG_SRC = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]+)(")')


def _embedded_fonts() -> str:
	"""The editor's own fonts as CSS, the font files inside it."""
	try:
		css = (FONTS_DIR / 'fonts.css').read_text(encoding='utf-8')
	except OSError:
		return ''

	def inline(match):
		try:
			data = (FONTS_DIR / match.group(1)).read_bytes()
		except OSError:
			return match.group(0)
		return f'url("data:font/woff2;base64,{base64.b64encode(data).decode("ascii")}")'
	return _FONT_URL.sub(inline, css)


def _print_css(page) -> str:
	return (
		f"@page {{ size: {page['width_in']}in {page['height_in']}in; margin: {page['margin_in']}in; }}\n"
		'@media print {\n'
		'\tbody { -webkit-print-color-adjust: exact; print-color-adjust: exact; }\n'
		'\tbody h1, body h2 { break-after: avoid; }\n'
		'\t/* a box stays on one page if it fits; a longer one runs on regardless */\n'
		'\tbody div.email, body div.journal, body pre, body figure, body div.figure-row, body div.footnote { break-inside: avoid; }\n'
		'}\n')


def printable_html(document: str, base_dir, styles=None, fallback_title='', print_now=False) -> str:
	"""A saved document as a page that stands alone. print_now opens the print dialog once it has loaded."""
	styles = styles or load_styles()
	base_dir = Path(base_dir)
	html = wrap_document(body_of(document), fallback_title=fallback_title, base_dir=base_dir, strict=False)

	def embed(match):
		src = htmllib.unescape(match.group(2))
		if not IMAGE_SRC_RE.match(src):
			return match.group(0)
		try:
			data = (base_dir / src).read_bytes()
		except OSError:
			return match.group(0)
		info = image_info(data)
		if not info:
			return match.group(0)
		kind = 'image/png' if info[0] == 'png' else 'image/jpeg'
		return f'{match.group(1)}data:{kind};base64,{base64.b64encode(data).decode("ascii")}{match.group(3)}'
	html = _IMG_SRC.sub(embed, html)
	css = _embedded_fonts() + book_css(load_senders(base_dir), styles) + _print_css(styles['page'])
	html = html.replace(f'<link rel="stylesheet" href="{BOOK_CSS}">', f'<style>\n{css}</style>')
	if print_now:
		html = html.replace('</body>', '<script>addEventListener("load", () => print())</script>\n</body>')
	return html
