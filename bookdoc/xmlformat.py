"""The book document format: a document as it is saved, its master copy, in XML.

A document on disk (document.xml in its folder: see documents.py) is one <document> holding a
block a line, each one of these:

	<heading>…</heading>                   chapter header
	<subheading>…</subheading>             section header
	<p>…</p>                               body paragraph
	<dinkus/>                              dinkus
	<codeblock>…</codeblock>               code block: its text as written, and footnote markers
	<figure src="images/x.png" width="3in"><caption>…</caption></figure>
	                                       picture with caption (width and caption may be left out;
	                                       without a width, a picture is its own size)
	<figurerow>                            pictures side by side: two or more <figure>s
		<figure src="…"/>
		<figure src="…"/>
	</figurerow>
	<journal style="casebook">             a journal entry: paragraphs, with headers and subheaders
		<heading>…</heading>               anywhere among them. style, if there, names the style in
		<subheading>…</subheading>         styles.json the entry takes in place of journal's own
		<p>…</p>
	</journal>
	<suspectlist>                          suspects, each with a level, 1 to 5 (shown as so many stars)
		<suspect name="…" level="4">
			<p>…</p>
		</suspect>
	</suspectlist>
	<message from="…" to="…">              a message (an email, a chat, a post): from and to are
		<p>…</p>                           plain text, and the sender's color is looked up by from
	</message>
	<footnotes>                            the notes, last of all
		<note id="ID"><p>…</p></note>
	</footnotes>

Inline, in any text above but a code block: <b>, <i>, <code> (inline code), <br/> and footnote
markers, <footnote id="ID"/>. A code block may hold markers, and nothing else but its text.

The rules the shapes follow, for any added later:
- A box (journal, suspectlist, suspect, message, figurerow, footnotes, note) holds only elements;
  text is held only by the elements for text (heading, subheading, p, codeblock, caption), and
  in those every
  character counts, spaces and newlines included. The tabs and newlines between the elements of
  a box are only for reading the file.
- Attributes are for values the program reads (a number, an ID, a name it matches, a size, a
  style); elements are for words a reader reads, which might one day want italics.
- An element is named for what it holds, the same wherever it is: a <heading> is a chapter's
  name at the top level of the document, and an entry's header in a journal.

A footnote is a marker in the text and a note in the footnotes block, the two sharing an ID
(any short string); they are numbered by the order of the markers, and the file holds no
numbers. A body paragraph may carry note="…": a note from the RTF importer about a paragraph it
could not match to a style (see format.py).

A no-break space is written &#160;, so it can be seen in the file. Characters XML can't hold at
all (control characters other than tab and newline) are left out.

The program writes every file in this one form (document_xml), reading the editor's blocks and
writing the whole file afresh on every save. A file is read strictly: anything not in the format
is refused, naming it and its line, rather than dropped on the next save; and a file that isn't
well-formed XML can't be read at all. (So a file may be edited by hand, and a slip is caught.)

Before format 3, documents were saved as HTML (document.html): see format.py, which reads them,
and read_document, which reads either. Older XML is read too, and written the new way: in format
3 a message was an <email> holding <from> and <to> elements; in formats 3 and 4 headers were
<chapter> and <section>; and in format 4 a casebook entry was a <casebook>, and an entry could
have a header and subheader only at its top, as <title> and <subtitle>.
"""
import re
from xml.parsers import expat

from .format import STYLE_NAME, UnknownContent, _plain, body_of, level_of, parse_html

DOC_FORMAT = 5  # 5: headings, journal styles (4: messages, casebooks, suspect lists; 3: XML; 2: HTML)

F = frozenset
MARK_TAGS = {'b': 'b', 'i': 'i', 'code': 'code'}
TEXT_KINDS = {'heading': 'chapter', 'subheading': 'section', 'p': 'body', 'codeblock': 'code'}
OLD_TEXT_KINDS = {'chapter': 'chapter', 'section': 'section'}  # (as formats 3 and 4 had them)
XML_TAGS = {'chapter': 'heading', 'section': 'subheading', 'body': 'p'}


class UnreadableDocument(UnknownContent):
	"""A file that isn't well-formed XML, so nothing of it can be read."""


# ---------------------------------------------------------------- XML -> blocks

class _Element:
	__slots__ = ('tag', 'attrs', 'children', 'line')

	def __init__(self, tag, attrs, line):
		self.tag, self.attrs, self.children, self.line = tag, attrs, [], line


def _tree(text: str) -> _Element:
	"""The file as elements, each knowing its line, its children elements and strings."""
	parser = expat.ParserCreate()
	parser.buffer_text = True
	stack, top = [], []

	def start(tag, attrs):
		element = _Element(tag, attrs, parser.CurrentLineNumber)
		(stack[-1].children if stack else top).append(element)
		stack.append(element)

	def end(tag):
		stack.pop()

	def data(text):
		if stack:
			children = stack[-1].children
			if children and isinstance(children[-1], str):
				children[-1] += text
			else:
				children.append(text)

	def doctype(*args):
		raise UnreadableDocument('The document has a <!DOCTYPE>, which the book’s file format has no place for.')

	parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, data
	parser.StartDoctypeDeclHandler = doctype
	try:
		parser.Parse(text, True)
	except expat.ExpatError as error:
		raise UnreadableDocument(f'The document isn’t well-formed XML, so it can’t be read ({error}).') from None
	return top[0]


# the attributes each element may have
_ATTRS = {
	'document': {'format'}, 'figure': {'src', 'width'}, 'footnote': {'id'}, 'note': {'id'},
	'message': {'from', 'to'}, 'suspect': {'name', 'level'}, 'journal': {'style'}}


class _Reader:
	def __init__(self):
		self.unknown = []  # what was passed over, and where

	def passed_over(self, what, line):
		self.unknown.append(f'{what} (line {line})')

	def check(self, element, allowed=None):
		"""Note any attribute the element may not have."""
		allowed = _ATTRS.get(element.tag, set()) if allowed is None else allowed
		for name in element.attrs:
			if name not in allowed:
				self.passed_over(f'{name}="…" on <{element.tag}>', element.line)

	def elements(self, box):
		"""The elements of a box; any text in it, but the spaces between them, is passed over."""
		for child in box.children:
			if isinstance(child, str):
				if child.strip():
					self.passed_over(f'“{" ".join(child.split())[:40]}”', box.line)
			else:
				yield child

	def document(self, root):
		if root.tag != 'document':
			self.passed_over(f'<{root.tag}> where <document> should be', root.line)
			return []
		self.check(root)
		blocks = []
		for element in self.elements(root):
			self.block(element, blocks)
		return blocks

	def block(self, element, blocks):
		tag = element.tag
		if tag in TEXT_KINDS or tag in OLD_TEXT_KINDS:
			self.check(element, {'note'} if tag == 'p' else set())
			block = {'type': {**TEXT_KINDS, **OLD_TEXT_KINDS}[tag], 'runs': self.runs(element, code=tag == 'codeblock')}
			if tag == 'p' and element.attrs.get('note'):
				block['note'] = element.attrs['note']
			blocks.append(block)
		elif tag == 'dinkus':
			self.check(element)
			for child in self.elements(element):
				self.passed_over(f'<{child.tag}> in <dinkus>', child.line)
			blocks.append({'type': 'dinkus'})
		elif tag == 'figure':
			blocks.append(self.figure(element))
		elif tag == 'figurerow':
			self.check(element)
			figures = [self.figure(child) for child in self.box(element, {'figure'})]
			blocks.extend([{'type': 'figures', 'figures': figures}] if len(figures) > 1 else figures)  # one is just a picture
		elif tag in ('journal', 'casebook'):  # (<casebook>, as format 4 had it)
			self.check(element)
			style = element.attrs.get('style') if tag == 'journal' else 'casebook'
			if style is not None and not STYLE_NAME.fullmatch(style):
				self.passed_over(f'style="{style}" (a style is a name in styles.json, as "casebook")', element.line)
				style = None
			inner = []
			for child in self.box(element, {'heading', 'subheading', 'p', 'title', 'subtitle'}):
				if child.tag == 'p':
					inner.append({'type': 'body', 'runs': self.paragraph(child)})
					continue
				self.check(child)
				runs = self.runs(child)
				if runs or child.tag in ('heading', 'subheading'):  # (format 4 wrote no empty <title>)
					inner.append({'type': 'chapter' if child.tag in ('heading', 'title') else 'section', 'runs': runs})
			blocks.append({'type': 'journal', 'style': None if style == 'journal' else style, 'blocks': inner})
		elif tag == 'suspectlist':
			self.check(element)
			blocks.append({'type': 'suspects', 'suspects': [self.suspect(child) for child in self.box(element, {'suspect'})]})
		elif tag == 'message':
			self.check(element)
			text = lambda name: [(element.attrs[name], F())] if element.attrs.get(name) else []
			blocks.append({
				'type': 'message', 'from': text('from'), 'to': text('to'),
				'paras': [self.paragraph(child) for child in self.box(element, {'p'})]})
		elif tag == 'email':  # (a message as format 3 had it)
			self.check(element)
			message = {'type': 'message', 'from': [], 'to': [], 'paras': []}
			for child in self.box(element, {'from', 'to', 'p'}):
				if child.tag == 'p':
					message['paras'].append(self.paragraph(child))
				else:
					self.check(child)
					message[child.tag] = self.runs(child)
			blocks.append(message)
		elif tag == 'footnotes':
			self.check(element)
			notes = []
			for child in self.box(element, {'note'}):
				self.check(child)
				if not child.attrs.get('id'):
					self.passed_over('<note> with no id', child.line)
					continue
				notes.append({'id': child.attrs['id'], 'paras': [self.paragraph(p) for p in self.box(child, {'p'})]})
			blocks.append({'type': 'footnotes', 'notes': notes})
		else:
			self.passed_over(f'<{tag}>', element.line)

	def box(self, element, allowed):
		"""The elements of a box that it may hold; any other is passed over."""
		for child in self.elements(element):
			if child.tag in allowed:
				yield child
			else:
				self.passed_over(f'<{child.tag}> in <{element.tag}>', child.line)

	def suspect(self, element):
		self.check(element)
		level = level_of(element.attrs.get('level'), None)
		if level is None:
			self.passed_over(f'level="{element.attrs.get("level", "")}" (a level is a whole number, 1 to 5)', element.line)
		name = element.attrs.get('name')
		return {
			'name': [(name, F())] if name else [], 'level': level or 1,
			'paras': [self.paragraph(child) for child in self.box(element, {'p'})]}

	def paragraph(self, element):
		self.check(element, set())
		return self.runs(element)

	def figure(self, element):
		self.check(element)
		width_in = None
		width = element.attrs.get('width')
		if width is not None:
			match = re.fullmatch(r'\s*(\d+(?:\.\d*)?|\.\d+)\s*in\s*', width)
			if match:
				width_in = float(match.group(1))
			else:
				self.passed_over(f'width="{width}" (a width is in inches, as "3in")', element.line)
		runs = []
		for child in self.box(element, {'caption'}):
			self.check(child)
			runs = self.runs(child)
		return {'type': 'figure', 'src': element.attrs.get('src'), 'runs': runs, 'width_in': width_in}

	def runs(self, element, code=False):
		"""The text of an element for text, as runs: (text, marks), or (ID, {'fnref'}) for a marker."""
		runs = []

		def add(text, marks):
			if not text:
				return
			if runs and runs[-1][1] == marks:
				runs[-1] = (runs[-1][0] + text, marks)
			else:
				runs.append((text, marks))

		def walk(node, marks):
			for child in node.children:
				if isinstance(child, str):
					add(child, marks)
					continue
				tag = child.tag
				if tag in MARK_TAGS and not code:
					self.check(child)
					walk(child, marks | {MARK_TAGS[tag]})
				elif tag == 'br':
					self.check(child)
					add('\n', marks)
				elif tag == 'footnote' and child.attrs.get('id'):
					self.check(child)
					runs.append((child.attrs['id'], F({'fnref'})))
				else:
					self.passed_over(f'<{tag}> in <{node.tag}>', child.line)
					walk(child, marks)  # its words are kept
		walk(element, F())
		return runs


def parse_xml(text: str, strict=False) -> list[dict]:
	"""The blocks of a saved document. Anything that isn't one of the format's shapes is passed
	over; with strict, it is refused instead (UnknownContent), naming what and where. A file that
	isn't well-formed XML is refused either way (UnreadableDocument)."""
	reader = _Reader()
	blocks = reader.document(_tree(text))
	if strict and reader.unknown:
		found = ', '.join(list(dict.fromkeys(reader.unknown))[:5])
		raise UnknownContent(f'The document holds something the book’s file format has no place for: {found}')
	return blocks


def is_xml(text: str) -> bool:
	return text.lstrip('\ufeff \t\r\n').startswith(('<?xml', '<document'))


def read_document(text: str, strict=False) -> list[dict]:
	"""The blocks of a saved document of any format: XML, or HTML as it was saved before."""
	return parse_xml(text, strict) if is_xml(text) else parse_html(body_of(text), strict)


# ---------------------------------------------------------------- blocks -> XML

# characters XML can't hold, even written as &#…;
_UNWRITABLE = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')


def _text(text: str) -> str:
	text = _UNWRITABLE.sub('', text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
	return text.replace('\xa0', '&#160;').replace('\r', '&#13;')


def _attr(value: str) -> str:
	return _text(value).replace('"', '&quot;').replace('\t', '&#9;').replace('\n', '&#10;')


def _marker(marker) -> str:
	return f'<footnote id="{_attr(marker)}"/>'


def _runs(runs) -> str:
	out = []
	for text, marks in runs:
		if 'fnref' in marks:
			out.append(_marker(text))
			continue
		piece = _text(text).replace('\n', '<br/>')
		for mark, tag in (('code', 'code'), ('i', 'i'), ('b', 'b')):  # bold outermost, as the editor writes it
			if mark in marks:
				piece = f'<{tag}>{piece}</{tag}>'
		out.append(piece)
	return ''.join(out)


def _figure(block) -> str:
	width = f' width="{block["width_in"]:g}in"' if block.get('width_in') else ''
	opening = f'<figure src="{_attr(block.get("src") or "")}"{width}'
	return f'{opening}><caption>{_runs(block["runs"])}</caption></figure>' if block['runs'] else f'{opening}/>'


def blocks_to_xml(blocks: list[dict]) -> str:
	"""The reverse of parse_xml: the blocks as the lines inside <document>, a block a line (and a
	line for each part of a box)."""
	lines = []
	for block in blocks:
		kind = block['type']
		if kind == 'dinkus':
			lines.append('<dinkus/>')
		elif kind == 'code':
			# (text as written: no marks, nor <br/> for a new line; but footnote markers)
			lines.append('<codeblock>' + ''.join(
				_marker(text) if 'fnref' in marks else _text(text) for text, marks in block['runs']) + '</codeblock>')
		elif kind == 'figure':
			lines.append(_figure(block))
		elif kind == 'figures':
			lines += ['<figurerow>', *(f'\t{_figure(figure)}' for figure in block['figures']), '</figurerow>']
		elif kind == 'footnotes':
			lines.append('<footnotes>')
			for note in block['notes']:
				paras = ''.join(f'<p>{_runs(runs)}</p>' for runs in note['paras'] or [[]])
				lines.append(f'\t<note id="{_attr(note["id"])}">{paras}</note>')
			lines.append('</footnotes>')
		elif kind == 'message':
			lines.append(f'<message from="{_attr(_plain(block["from"]))}" to="{_attr(_plain(block["to"]))}">')
			lines += [f'\t<p>{_runs(runs)}</p>' for runs in block['paras']]
			lines.append('</message>')
		elif kind == 'journal':
			lines.append(f'<journal style="{_attr(block["style"])}">' if block.get('style') else '<journal>')
			for inner in block['blocks']:
				tag = XML_TAGS[inner['type']]
				lines.append(f'\t<{tag}>{_runs(inner["runs"])}</{tag}>')
			lines.append('</journal>')
		elif kind == 'suspects':
			lines.append('<suspectlist>')
			for suspect in block['suspects']:
				lines.append(f'\t<suspect name="{_attr(_plain(suspect["name"]))}" level="{suspect["level"]}">')
				lines += [f'\t\t<p>{_runs(runs)}</p>' for runs in suspect['paras']]
				lines.append('\t</suspect>')
			lines.append('</suspectlist>')
		else:
			tag = XML_TAGS[kind]
			note = f' note="{_attr(block["note"])}"' if block.get('note') else ''
			lines.append(f'<{tag}{note}>{_runs(block["runs"])}</{tag}>')
	return ''.join(line + '\n' for line in lines)


def document_xml(blocks: list[dict]) -> str:
	"""The whole file for a document's blocks."""
	blocks = blocks or [{'type': 'body', 'runs': []}]  # an empty document is one empty paragraph
	return f'<?xml version="1.0" encoding="utf-8"?>\n<document format="{DOC_FORMAT}">\n{blocks_to_xml(blocks)}</document>\n'
