"""A document as Markdown: plain text that reads well as it is, and shows with its formatting in
anything that renders Markdown (CommonMark, with footnotes as GitHub and Pandoc have them).

	# Chapter                       chapter header
	## Section                      section header
	A paragraph.                    body paragraphs, a blank line apart: **bold**, *italic* and
	                                `inline code`; a line broken in two ends in a backslash
	* * *                           dinkus
	```                             code block, in a fence longer than any run of backticks in it
	![](images/x.png)\\              picture, its caption on the line below it (pictures side by
	The caption.                    side come one after the other)
	> **Header**\\                   journal entry: a quotation; a header in bold, a subheader in
	> *Subheader*                   italics (on the next line, straight under a header)
	>
	> Day one.
	- **Edwin Albright** ★★★★       suspect list: a list, each suspect's name and stars, then what
	                                is said of them, indented under it
	  Strong evidence.
	> **From:** ALICE\\              message: a quotation, its From and To lines first
	> **To:** BOB
	>
	> The message.
	Text.[^1]                       a footnote marker, numbered in the order the markers come
	[^1]: The note.                 the notes, last; a note's later paragraphs indented
	    Its second paragraph.

Each kind of block has one way of being written, so the file is regular, but nothing reads it
back: the saved XML is the document (see xmlformat.py). What Markdown can't show is left out:
picture sizes and rows, sender colors, the importer's notes, and empty paragraphs. Pictures are
referred to as they are in the document's folder (images/…), so they show if the file is put
there.
"""
import re

from .format import footnote_numbers
from .typography import space_quotes

DELIMITERS = {'b': '**', 'i': '*'}
DINKUS = '* * *'
STAR = '★'

# characters that would otherwise be read as Markdown, anywhere in a line
_SPECIAL = re.compile(r'([\\`*_\[\]<])')

# what would make the start of a line something other than text: a header, a quotation, a list
# item, a line underlining the one above. (The mark to escape is group 2, or the . or ) of a
# numbered item, the last character of group 3.)
_LINE_START = re.compile(r'(\s*)(?:(#{1,6}|>|[-+](?=\s|$)|[=-](?=[=-]*\s*$))|(\d{1,9}[.)])(?=\s|$))')


def _escape(text: str) -> str:
	return _SPECIAL.sub(r'\\\1', text)


def _code_span(text: str) -> str:
	text = text.replace('\n', ' ')
	fence = '`' * (max((len(run) for run in re.findall('`+', text)), default=0) + 1)
	pad = ' ' if text.startswith('`') or text.endswith('`') else ''
	return f'{fence}{pad}{text}{pad}{fence}'


def _inline(runs, numbers) -> str:
	"""Runs as Markdown, a line break left as a newline. Spaces at the edges of bold or italic
	go outside the marks, where Markdown needs them."""
	out, stack, spaces = [], [], ''  # (spaces: what comes before the next text, still to be placed)

	def close_to(wanted):
		while stack and not set(stack) <= wanted:
			out.append(DELIMITERS[stack.pop()])

	for text, marks in space_quotes(runs):
		if 'fnref' in marks:
			out.append(spaces + f'[^{numbers[text]}]')
			spaces = ''
			continue
		core = text.strip(' \t\n')
		if not core:
			spaces += text
			continue
		lead = text[:len(text) - len(text.lstrip(' \t\n'))]
		trail = text[len(text.rstrip(' \t\n')):]
		wanted = marks & DELIMITERS.keys()
		close_to(wanted)
		out.append(spaces + lead)
		spaces = trail
		for mark in DELIMITERS:
			if mark in wanted and mark not in stack:
				out.append(DELIMITERS[mark])
				stack.append(mark)
		out.append(_code_span(core) if 'code' in marks else _escape(core))
	close_to(set())
	out.append(spaces)
	return ''.join(out)


def _line(line: str) -> str:
	"""A line of a paragraph, so that it can only be read as text."""
	line = line.lstrip(' \t')  # (four spaces would make it code)
	match = _LINE_START.match(line)
	if not match:
		return line
	at = match.end(3) - 1 if match.group(3) else match.start(2)
	return line[:at] + '\\' + line[at:]


def _paragraph(text: str) -> str:
	"""Inline Markdown as a paragraph: its lines made safe, a line break a backslash at the end of
	the line. Empty if there is nothing in it."""
	text = text.strip(' \t\n')
	if not text:
		return ''
	return '\\\n'.join(_line(line) or '\\' for line in text.split('\n'))


def _quotation(paragraphs) -> str:
	text = '\n\n'.join(p for p in paragraphs if p)
	return '\n'.join(f'> {line}' if line else '>' for line in text.split('\n')) if text else ''


def _heading(level: int, text: str) -> str:
	text = ' '.join(text.split())
	if re.search(r'(?:^|\s)#+$', text):  # (a heading's closing #s are taken off)
		text = text[:-1] + '\\#'
	return f'{"#" * level} {text}' if text else ''


def _picture(figure, inline) -> str:
	src = figure.get('src') or ''
	if re.search(r'[\s()<>]', src):
		src = f'<{src}>'
	caption = _paragraph(inline(figure['runs']))
	return f'![]({src})' + (f'\\\n{caption}' if caption else '')


def _marked(runs, mark):
	"""runs all given mark (but footnote markers)."""
	return [(text, marks if 'fnref' in marks else marks | {mark}) for text, marks in runs]


def _suspect(suspect, inline) -> str:
	name = inline(_marked(suspect['name'], 'b'))
	paragraphs = [_paragraph(inline(runs)) for runs in suspect['paras']]
	item = '\n\n'.join([_paragraph(f'{name} {STAR * suspect["level"]}'.strip())] + [p for p in paragraphs if p])
	return '- ' + item.replace('\n', '\n  ').replace('\n  \n', '\n\n')


def _journal(block, inline) -> list[str]:
	"""A journal entry's paragraphs: its headers bold and subheaders italic, a subheader straight
	under a header on the header's next line."""
	paragraphs, last = [], None
	for inner in block['blocks']:
		kind = inner['type']
		text = inline(_marked(inner['runs'], {'chapter': 'b', 'section': 'i'}[kind]) if kind != 'body' else inner['runs'])
		if kind == 'section' and last == 'chapter' and paragraphs:
			paragraphs[-1] += '\n' + text
		else:
			paragraphs.append(text)
		last = kind
	return [_paragraph(text) for text in paragraphs]


def to_markdown(blocks: list[dict]) -> str:
	numbers = footnote_numbers(blocks)
	notes = [note for block in blocks if block['type'] == 'footnotes' for note in block['notes']]
	for note in notes:  # (a note whose marker is gone comes after the rest)
		numbers.setdefault(note['id'], len(numbers) + 1)

	def inline(runs):
		return _inline(runs, numbers)

	parts = []
	for block in blocks:
		kind = block['type']
		if kind in ('chapter', 'section'):
			parts.append(_heading(1 if kind == 'chapter' else 2, inline(block['runs'])))
		elif kind == 'body':
			parts.append(_paragraph(inline(block['runs'])))
		elif kind == 'dinkus':
			parts.append(DINKUS)
		elif kind == 'code':
			text = ''.join(text for text, marks in block['runs'] if 'fnref' not in marks)
			fence = '`' * max(3, max((len(run) + 1 for run in re.findall('`+', text)), default=0))
			parts.append(f'{fence}\n{text}\n{fence}')
			# its markers can't be shown inside it: they come just after it
			parts.append(''.join(f'[^{numbers[text]}]' for text, marks in block['runs'] if 'fnref' in marks))
		elif kind == 'figure':
			parts.append(_picture(block, inline))
		elif kind == 'figures':
			parts += [_picture(figure, inline) for figure in block['figures']]
		elif kind == 'journal':
			parts.append(_quotation(_journal(block, inline)))
		elif kind == 'suspects':
			parts.append('\n\n'.join(_suspect(suspect, inline) for suspect in block['suspects']))
		elif kind == 'message':
			heads = [f'**{label}:** {text}' for label, text in (('From', inline(block['from'])), ('To', inline(block['to']))) if text.strip()]
			parts.append(_quotation([_paragraph('\n'.join(heads))] + [_paragraph(inline(runs)) for runs in block['paras']]))
	for note in sorted(notes, key=lambda note: numbers[note['id']]):
		paragraphs = [_paragraph(inline(runs)) for runs in note['paras']]
		first, rest = (paragraphs or [''])[0], [p for p in paragraphs[1:] if p]
		text = '\n\n'.join([first] + rest).replace('\n', '\n    ').replace('\n    \n', '\n\n')
		parts.append(f'[^{numbers[note["id"]]}]: {text}'.rstrip())
	return '\n\n'.join(part for part in parts if part) + '\n'
