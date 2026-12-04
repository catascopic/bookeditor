"""A document as HTML, read into blocks and blocks written as HTML: the form the editor and the
server pass a document in, and the page printed from it. (A document is saved as XML: see
xmlformat.py. Before format 3 it was saved as the HTML file described here, document.html,
which is still read for documents and versions from then.)

The blocks, one per line, use only these shapes:

        <h1>…</h1>                      chapter header (in a journal entry, a header)
        <h2>…</h2>                      section header (in a journal entry, a subheader)
        <p>…</p>                        body paragraph
        <hr>                            dinkus
        <pre><code>…</code></pre>       code block (text as written, and footnote markers)
        <figure><img src="images/x.png" style="width: 3in"><figcaption>…</figcaption></figure>   picture with caption
        (the width is optional: without one, a picture is its own size; either way, no wider than the style allows)
        <div class="figure-row"><figure>…</figure><figure>…</figure>…</div>   pictures side by side
        (each picture at its own width, or if none has one, all one height filling the column; bottoms
        and captions lined up. On save the row is given its layout as style="grid-template-columns: …;
        width: …", worked out by row_widths)
        <div class="journal" data-style="casebook"><h1>…</h1><h2>…</h2><p>…</p>…</div>
        (a journal entry: paragraphs, and headers and subheaders anywhere among them; data-style,
        if there, names the style in styles.json it takes in place of journal's own)
        <div class="suspects"><div class="suspect" data-level="4"><div class="suspect-name">…</div><p>…</p>…</div>…</div>
        (a suspect list: each suspect's name, its level, 1 to 5, shown as stars, and paragraphs about them)
        <div class="message" data-from="alice"><div class="message-from">…</div><div class="message-to">…</div><p>…</p>…</div>
        (data-from is the sender, written on save for the document's own sender colors to color the message by)
        <div class="footnotes"><div class="footnote" id="fn-ID"><a class="fnback" href="#fnref-ID">1</a><div class="footnote-text"><p>…</p>…</div></div>…</div>

Read too, as they were written before: a message as div.email (with email-from and email-to), a
casebook entry as div.casebook, and an entry's header and subheader at its top as div.box-title
and div.box-subtitle (empty when it had none).

Inline: <strong>, <em>, <code> (inline code), <br>, and footnote markers:
        <sup class="fnref"><a id="fnref-ID" href="#fn-ID">1</a></sup>

A footnote is a marker in the text and a note in the footnotes block, which comes last;
the two share an ID (any short string). The numbers written into the file are only for
reading it in a browser: the editor renumbers on every change, and the RTF export numbers
the markers in the order they appear. In blocks, a marker is the run (ID, {'fnref'}).
A code block is the one place with no other inline shapes: its text is as written, and it may
hold markers.

What the editor sends is read strictly (parse_document with strict): a save holding anything
else is refused rather than have it lost. A complete page (document_html) has a short fixed
<head> linking to ../book.css, which the editor writes into the documents folder; data-from
and a row's layout are worked out afresh each time it is written.

The message colors are the document's own, kept in senders.txt beside it (see documents.py).
From them a page's <head> is given the rules that color the messages:
        <style id="sender-colors">body div.message[data-from="alice"] { --sender: …; }</style>
A message takes the color of the sender whose name is its From line (capitals and spacing
aside). Between the editor and the server the table travels with the blocks, as data ahead
of them that is never run:
        <script type="application/json" id="senders">[{"name": "ALICE", "color": "#b3261e"}, …]</script>
(A file saved before documents had folders may hold that <script> in its <head>, or have
no table at all, its colors then being the folder's senders.json: see senders_of.)

A body paragraph may carry data-note="…": a note from the RTF importer about a paragraph
it could not match to a style. The editor lists these until they are dealt with; the RTF
export ignores them.
"""
import html as htmllib
import json
import re
from html.parser import HTMLParser

from .styles import clean_senders, load_senders, load_styles, sender_key
from .css import sender_rules
from .pictures import row_widths


# A run is (text, marks) where marks is a frozenset drawn from {'b', 'i', 'code'}.
MARK_TAGS = {'strong': 'b', 'b': 'b', 'em': 'i', 'i': 'i', 'code': 'code'}


TEXT_TAGS = {'h1': 'chapter', 'h2': 'section', 'p': 'para', 'pre': 'code'}


# ---------------------------------------------------------------- HTML -> blocks

DIV_KINDS = (
	'message-from', 'message-to', 'message', 'journal', 'suspects', 'suspect', 'suspect-name',
	'footnotes', 'footnote', 'footnote-text', 'figure-row',
	'email-from', 'email-to', 'email', 'casebook', 'box-title', 'box-subtitle')  # (the last, as written before)
OLD_DIV_KINDS = {'email-from': 'message-from', 'email-to': 'message-to', 'email': 'message', 'casebook': 'journal'}

TAGS = {'chapter': 'h1', 'section': 'h2', 'body': 'p'}

# a journal entry's style: a name in styles.json (see journal_style)
STYLE_NAME = re.compile(r'[a-z][a-z0-9_-]*')


LEVELS = range(1, 6)  # a suspect's level: how many stars


def level_of(value, default=1) -> int:
	"""A suspect's level from text, or default if it isn't one."""
	try:
		level = int(str(value).strip())
	except (TypeError, ValueError):
		return default
	return level if level in LEVELS else default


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
		self.container = None  # the message/journal/suspects/footnotes block being filled, if any
		self.suspect = None  # the suspect being read, in a suspect list: {'name', 'level', 'paras'}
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
		self.senders_text = None  # the JSON of the sender table, once its <script> is seen
		self.in_senders = False  # inside that <script>
		self.in_sender_style = False  # inside <style id="sender-colors">, worked out from the table, so not read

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
		if tag == 'script' and attrs.get('id') == 'senders':
			self.in_senders, self.senders_text = True, ''
			return
		if tag == 'style' and attrs.get('id') == 'sender-colors':
			self.in_sender_style = True
			return
		if not self.known(tag, classes):
			self.unknown.append(f'<{tag}>')
		if tag in TEXT_TAGS:
			self._open(TEXT_TAGS[tag], attrs.get('data-note'))
		elif tag == 'div':
			found = next((k for k in DIV_KINDS if k in classes), None)
			kind = OLD_DIV_KINDS.get(found, found)
			self.divs.append(kind)
			if kind == 'message-from':
				self._open('from')
			elif kind == 'message-to':
				self._open('to')
			elif kind == 'message':
				self.container = {'type': 'message', 'from': [], 'to': [], 'paras': []}
			elif kind == 'journal':
				style = attrs.get('data-style') or ('casebook' if found == 'casebook' else None)
				if style is not None and not STYLE_NAME.fullmatch(style):
					self.unknown.append(f'data-style="{style}"')
					style = None
				self.container = {'type': 'journal', 'style': None if style == 'journal' else style, 'blocks': []}
			elif kind == 'box-title':
				self._open('title')
			elif kind == 'box-subtitle':
				self._open('subtitle')
			elif kind == 'suspects':
				self.container = {'type': 'suspects', 'suspects': []}
			elif kind == 'suspect':
				self.suspect = {'name': [], 'level': level_of(attrs.get('data-level')), 'paras': []}
			elif kind == 'suspect-name':
				self._open('name')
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
		if tag == 'script' and self.in_senders:
			self.in_senders = False
		elif tag == 'style' and self.in_sender_style:
			self.in_sender_style = False
		elif tag in TEXT_TAGS or tag == 'figcaption':
			self._close()
		elif tag == 'div':
			kind = self.divs.pop() if self.divs else None
			if kind in ('message-from', 'message-to', 'box-title', 'box-subtitle', 'suspect-name'):
				self._close()
			elif kind == 'suspect' and self.suspect is not None:
				if self.container and self.container['type'] == 'suspects':
					self.container['suspects'].append(self.suspect)
				self.suspect = None
			elif kind == 'figure-row' and self.row is not None:
				figures = self.row['figures']  # a row needs two pictures: one is just a picture
				self.blocks.extend([self.row] if len(figures) > 1 else figures)
				self.row = None
			elif kind == 'footnote' and self.note is not None:
				if self.note['id'] and self.container and self.container['type'] == 'footnotes':
					self.container['notes'].append(self.note)
				self.note = None
			elif kind in ('message', 'journal', 'suspects', 'footnotes') and self.container is not None:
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
		if self.in_senders:
			self.senders_text += data
			return
		if self.in_sender_style:
			return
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
			if self.container and self.container['type'] == 'message':
				self.container[kind] = runs
		elif kind in ('title', 'subtitle'):  # (an entry's header and subheader, as they were written before)
			if runs and self.container and self.container['type'] == 'journal':
				self.container['blocks'].append({'type': 'chapter' if kind == 'title' else 'section', 'runs': runs})
		elif kind == 'name':
			if self.suspect is not None:
				self.suspect['name'] = runs
		elif kind == 'para' and self.note is not None:
			self.note['paras'].append(runs)
		elif kind == 'para' and self.suspect is not None:
			self.suspect['paras'].append(runs)
		elif kind in ('para', 'chapter', 'section') and self.container and self.container['type'] == 'journal':
			self.container['blocks'].append({'type': 'body' if kind == 'para' else kind, 'runs': runs})
		elif kind == 'para' and self.container is not None:
			if 'paras' in self.container:
				self.container['paras'].append(runs)
			else:
				self.unknown.append('a paragraph in a suspect list but not in a suspect')
		else:
			block = {'type': 'body' if kind == 'para' else kind, 'runs': runs}
			if import_note and kind == 'para':
				block['note'] = import_note
			self.blocks.append(block)


def parse_document(html: str, strict=False) -> tuple[list[dict], list[dict] | None]:
	"""The blocks of a document's HTML and its sender table (None if it has none). Anything
	that isn't one of the format's shapes is passed over; with strict, it is raised instead
	(UnknownContent), naming what it is, so that a save never loses what it can't read."""
	parser = _DocParser()
	parser.feed(html)
	parser.close()
	if strict and parser.unknown:
		found = ', '.join(list(dict.fromkeys(parser.unknown))[:5])
		raise UnknownContent(f'The document holds something the book’s file format has no place for: {found}')
	senders = None
	if parser.senders_text is not None:
		try:
			senders = clean_senders(json.loads(parser.senders_text))
		except ValueError:
			senders = []
	return parser.blocks, senders


def parse_html(html: str, strict=False) -> list[dict]:
	"""The blocks of a document's HTML: see parse_document."""
	return parse_document(html, strict)[0]


def senders_script(senders) -> str:
	"""The sender table as the <script> that holds it. "<" is escaped so no name can end the script."""
	return '<script type="application/json" id="senders">' + json.dumps(
		clean_senders(senders), ensure_ascii=False).replace('<', '\\u003c') + '</script>\n'


def senders_of(document: str, base_dir=None) -> list[dict]:
	"""The sender table of a file from before documents had folders: the one in its <head>, or
	for a file with none, the entries of the folder's old senders.json (in base_dir) for the
	senders it uses."""
	blocks, senders = parse_document(document)
	if senders is not None:
		return senders
	if not base_dir:
		return []
	used = {sender_key(_plain(block['from'])) for block in blocks if block['type'] == 'message'}
	return [sender for sender in load_senders(base_dir) if sender_key(sender['name']) in used]


def editor_text(blocks, senders) -> str:
	"""What the editor is given for a document: its sender table, then its blocks."""
	return senders_script(senders) + blocks_to_html(blocks)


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
	if block['type'] == 'message':
		return block['paras']
	if block['type'] == 'journal':
		return [inner['runs'] for inner in block['blocks']]
	if block['type'] == 'suspects':
		return [runs for suspect in block['suspects'] for runs in suspect['paras']]
	if block['type'] in ('chapter', 'section', 'body', 'code', 'figure'):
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
	file is written in. Each message is tagged with its sender (data-from) for book.css to
	color it; given base_dir, the documents folder, each row of pictures is given its layout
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
			# (text as written: no marks, nor <br> for a new line; but footnote markers)
			text = ''.join(_marker_html(text, numbers.get(text, '?')) if 'fnref' in marks else _text_html(text)
				for text, marks in block['runs'])
			lines.append(f'<pre><code>{text}</code></pre>')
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
		elif kind == 'message':
			sender = htmllib.escape(sender_key(_plain(block['from'])), quote=True)
			lines.append(f'<div class="message" data-from="{sender}">')
			lines.append(f'<div class="message-from">{runs_html(block["from"])}</div>')
			lines.append(f'<div class="message-to">{runs_html(block["to"])}</div>')
			lines += [f'<p>{runs_html(runs)}</p>' for runs in block['paras']]
			lines.append('</div>')
		elif kind == 'journal':
			style = f' data-style="{htmllib.escape(block["style"], quote=True)}"' if block.get('style') else ''
			lines.append(f'<div class="journal"{style}>')
			for inner in block['blocks']:
				tag = TAGS[inner['type']]
				lines.append(f'<{tag}>{runs_html(inner["runs"])}</{tag}>')
			lines.append('</div>')
		elif kind == 'suspects':
			lines.append('<div class="suspects">')
			for suspect in block['suspects']:
				lines.append(f'<div class="suspect" data-level="{level_of(suspect["level"])}">')
				lines.append(f'<div class="suspect-name">{runs_html(suspect["name"])}</div>')
				lines += [f'<p>{runs_html(runs)}</p>' for runs in suspect['paras']]
				lines.append('</div>')
			lines.append('</div>')
		else:
			tag = TAGS[kind]
			note = f' data-note="{htmllib.escape(block["note"], quote=True)}"' if block.get('note') else ''
			lines.append(f'<{tag}{note}>{runs_html(block["runs"])}</{tag}>')
	return '\n'.join(lines) + '\n'


# ---------------------------------------------------------------- a complete page

BOOK_CSS = 'book.css'
BOOK_CSS_HREF = '../book.css'  # from a document's folder


_BODY = re.compile(r'<body[^>]*>(.*)</body>', re.DOTALL | re.IGNORECASE)


def body_of(document: str) -> str:
	"""The blocks of a saved file (all of it, for a file with no <body>)."""
	match = _BODY.search(document)
	return (match.group(1) if match else document).strip() + '\n'


def document_html(blocks: list[dict], title: str, base_dir=None, styles=None, senders=()) -> str:
	"""A complete HTML page for a document's blocks (see printpage.py), titled with the document's
	name. base_dir is the document's folder, where its pictures are (for rows of them). senders is
	its table of message colors."""
	blocks = blocks or [{'type': 'body', 'runs': []}]  # an empty document is one empty paragraph
	return (
		'<!DOCTYPE html>\n'
		'<html lang="en">\n'
		'<head>\n'
		'<meta charset="utf-8">\n'
		'<meta name="generator" content="bookeditor">\n'
		f'<title>{htmllib.escape(title)}</title>\n'
		f'<link rel="stylesheet" href="{BOOK_CSS_HREF}">\n'
		f'<style id="sender-colors">\n{sender_rules(clean_senders(senders))}</style>\n'
		'</head>\n'
		'<body>\n'
		f'{blocks_to_html(blocks, base_dir, styles)}'
		'</body>\n'
		'</html>\n')
