"""The book document format: the saved HTML (the master copy) read into blocks, and blocks
written as HTML.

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
import html as htmllib
import re
from html.parser import HTMLParser

from .styles import load_styles, sender_key
from .pictures import row_widths


# A run is (text, marks) where marks is a frozenset drawn from {'b', 'i', 'code'}.
MARK_TAGS = {'strong': 'b', 'b': 'b', 'em': 'i', 'i': 'i', 'code': 'code'}


TEXT_TAGS = {'h1': 'chapter', 'h2': 'section', 'p': 'para', 'pre': 'code'}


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
