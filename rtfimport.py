"""Import RTF documents into the editor's format, and check them against the book's styles.

	python rtfimport.py document.rtf            writes document.html next to it, and reports
	python rtfimport.py document.rtf --check    reports only; writes nothing
	python rtfimport.py my-book-folder         every .rtf in the folder

Each RTF paragraph is compared with the styles in styles.json (font, size, alignment,
indents, and bold/italic where the style calls for them) and comes out one of three ways:

	matched   it fits a style exactly
	fixed     it nearly fits one; it is imported as that style and the difference is listed
	unknown   it fits nothing; it is imported as body text carrying a note, which the
	          editor shows in its problems list until you give it a style or dismiss it

Footnotes: a superscript [keyword] in the text is a footnote marker, and its note is the
paragraph starting [keyword] (capitals aside) under a "Footnotes" heading near the end,
with any paragraphs after it that don't start with a [keyword] of their own.
The keywords become numbers, 1, 2, 3... in the order the markers appear. Footnotes as the
editor's own exports write them work too: a marker and a label made from the templates in
styles.json ("[1]" in the text; a tab, "1." and a tab starting the note).

Pictures side by side are a paragraph holding several pictures, or a table as the export
writes one: a row with a picture in each cell, and under it a row of their captions. Any
other table is taken apart, each cell a paragraph of its own.

Checking is importing without saving, so there is only one set of rules.

The RTF itself is read by the separate `rtfparser` project.  It is looked for as an
installed module, then in the folder named by the RTFPARSER_PATH environment variable,
then in a folder called rtfparser beside this project.
"""
import argparse
import os
import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

import bookdoc

HERE = Path(__file__).parent
ALIGNMENTS = {'c': 'centered', 'r': 'right-aligned', 'j': 'justified'}
TWIPS_PER_INCH = 1440
INDENT_TOLERANCE = 40  # twips; about 1/36 inch
STYLE_NAMES = {
	'chapter': 'Chapter', 'section': 'Section', 'body': 'Body', 'journal': 'Journal',
	'code': 'Code block', 'message': 'Message',
}
DINKUS_CHARS = set('✻✽✱＊*⁂')
FOOTNOTE_KEY = re.compile(r'\[\s*([^\[\]]+?)\s*\]')  # [keyword], as a superscript marker
UNBROKEN_PREFIX = re.compile('(?<![\\w\u2011-])([^\\W_])\u2011(?=[^\\W_])')  # T\u2011junction
NOTE_LABEL = re.compile(r'^\s*\[\s*([^\[\]]+?)\s*\]\s*')  # [keyword] starting a note


def numbered(template: str):
	"""A regular expression for a footnote's marker or label as the export writes it from its
	template in styles.json ("[{n}]" -> "[3]"), the number its one group; None without {n}."""
	before, n, after = template.partition('{n}')
	return re.escape(before.strip()) + r'\s*(\d+)\s*' + re.escape(after.strip()) if n else None


def load_parser():
	"""The rtfparser module, wherever it lives (see the top of this file)."""
	try:
		import rtfparser
	except ImportError:
		folder = Path(os.environ.get('RTFPARSER_PATH') or HERE.parent / 'rtfparser')
		if not (folder / 'rtfparser.py').exists():
			raise ImportError(
				f'The RTF parser was not found in {folder}. Set the RTFPARSER_PATH environment '
				'variable to the folder that holds rtfparser.py.') from None
		sys.path.insert(0, str(folder))
		import rtfparser
	# The parser turns \endash into a plain hyphen. Until that is fixed there, correct it
	# here, so en dashes in a document survive the import.
	if rtfparser.ESCAPE.get('endash') == '-':
		rtfparser.ESCAPE['endash'] = '\N{EN DASH}'
	return rtfparser


# ---------------------------------------------------------------- reading the RTF

@dataclass
class Run:
	text: str
	font: str
	size: float  # points
	bold: bool
	italic: bool
	picture: object = None  # an rtfparser Picture, for a run that is an embedded picture
	superscript: bool = False


@dataclass
class Para:
	number: int  # counting from 1, as a reader would count paragraphs in the RTF
	runs: list
	align: str
	indent: int  # twips
	first_line: int
	cell: tuple = None  # (row, column) in a table, rows counted through the whole document

	def __post_init__(self):
		self.text = ''.join(run.text for run in self.runs)
		self.pictures = [run.picture for run in self.runs if run.picture is not None]
		self.blank = not self.text.strip() and not self.pictures
		# what most of the paragraph's text looks like
		weights = {}
		inked = [run for run in self.runs if run.text.strip()] or [run for run in self.runs if run.picture is None]
		for run in inked:
			weights[(run.font, run.size)] = weights.get((run.font, run.size), 0) + max(1, len(run.text.strip()))
		self.font, self.size = max(weights, key=weights.get) if weights else ('', 0)
		total = sum(len(run.text.strip()) for run in inked) or 1
		# "mostly", so a heading with one emphasised word still counts as the heading's style
		self.bold = sum(len(run.text.strip()) for run in inked if run.bold) / total > 0.5
		self.italic = sum(len(run.text.strip()) for run in inked if run.italic) / total > 0.5

	def excerpt(self, length=70):
		text = ' '.join(self.text.split())
		return text if len(text) <= length else text[:length - 1].rstrip() + '…'

	def describe(self):
		parts = [f'{self.font} {self.size:g}pt']
		if self.bold:
			parts.append('bold')
		if self.italic:
			parts.append('italic')
		look = ' '.join(parts) + f', {self.align}'
		if self.indent:
			look += f', indented {self.indent / TWIPS_PER_INCH:g}in'
		if self.first_line:
			look += f', first line indented {self.first_line / TWIPS_PER_INCH:g}in'
		return look


def read_paragraphs(path) -> list[Para]:
	rtf = load_parser()
	paragraphs = []

	class Collector(rtf.Handler):
		def __init__(self, doc):
			super().__init__(doc)
			self.runs = []
			self.at_row = self.at_column = 0  # the table cell being read, while in a table

		def add(self, text, picture=None):
			prop, doc = self.prop, self._doc
			font = doc.fonts.get(prop.get('f', doc.deff))
			self.runs.append(Run(
				text, font.name if font else '', (prop.get('fs') or 24) / 2,
				bool(prop.get('b')), bool(prop.get('i')), picture, bool(prop.get('super'))))

		def write(self, text):
			self.add(text)

		def hyperlink(self, text, url):
			self.add(text)

		def picture(self, pic):
			self.add('', pic)

		def par(self, in_cell=False):
			prop = self.prop
			paragraphs.append(Para(
				len(paragraphs) + 1, self.runs, ALIGNMENTS.get(prop.get('q'), 'left'),
				int(prop.get('li') or 0), int(prop.get('fi') or 0),
				(self.at_row, self.at_column) if in_cell or prop.get('intbl') else None))
			self.runs = []

		def cell(self):  # the end of a table cell's last paragraph
			self.par(in_cell=True)
			self.at_column += 1

		def row(self):  # the end of a table row
			self.at_row, self.at_column = self.at_row + 1, 0

		def page_break(self):
			pass

		def end_doc(self):
			if any(run.text.strip() or run.picture is not None for run in self.runs):
				self.par()  # text after the last \par

	class Parser(rtf.Parser):
		# The parser itself passes over tables' \cell and \row, which would run every cell of a
		# row and the paragraph after it together. Its control words are methods named after them.
		def _cell(self):
			if self.dest is self.output:
				self.output.cell()

		def _row(self):
			if self.dest is self.output:
				self.output.row()

	Parser(Collector).parse(path)
	return paragraphs


def join_code(runs):
	"""Code runs with neighboring plain text made one run."""
	out = []
	for text, marks in runs:
		if out and not marks and not out[-1][1]:
			out[-1] = (out[-1][0] + text, marks)
		elif text or marks:
			out.append((text, marks))
	return out


def drop_chars(runs, count):
	"""runs without their first count characters of text."""
	out = []
	for run in runs:
		if count >= len(run.text) and run.picture is None:
			count -= len(run.text)
			continue
		out.append(replace(run, text=run.text[count:]) if count else run)
		count = 0
	return out


# ---------------------------------------------------------------- the report

@dataclass
class Issue:
	number: int  # paragraph number in the RTF
	text: str  # how the paragraph starts
	message: str


@dataclass
class Report:
	paragraphs: int = 0  # paragraphs with something in them
	blank_lines: int = 0  # empty paragraphs dropped, since spacing is automatic now
	fixed: list = field(default_factory=list)
	unknown: list = field(default_factory=list)

	def summary(self):
		# counted by paragraph: one paragraph can collect several notes
		unknown = {issue.number for issue in self.unknown}
		fixed = {issue.number for issue in self.fixed} - unknown
		exact = max(0, self.paragraphs - len(unknown) - len(fixed))
		parts = [f'{exact} match']
		if fixed:
			parts.append(f'{len(fixed)} normalised')
		parts.append('1 needs a style' if len(unknown) == 1 else f'{len(unknown)} need a style')
		return f"{self.paragraphs} paragraph{'' if self.paragraphs == 1 else 's'}: {', '.join(parts)}"

	def to_dict(self):
		return {
			'summary': self.summary(), 'paragraphs': self.paragraphs, 'blank_lines': self.blank_lines,
			'fixed': [vars(issue) for issue in self.fixed],
			'unknown': [vars(issue) for issue in self.unknown],
		}


# ---------------------------------------------------------------- RTF paragraphs -> blocks

class Importer:
	"""Turns RTF paragraphs into the editor's blocks (the same shapes bookdoc.parse_html gives).

	store_picture(data, kind) saves an embedded picture and returns the src to use for it;
	leave it out to check a file without saving anything.
	"""

	def __init__(self, styles=None, store_picture=None):
		self.styles = styles or bookdoc.load_styles()
		self.kinds = self.styles['blocks']
		self.code_font = self.styles['inline_code']['font']
		self.notes_style = self.kinds['footnotes']
		# fonts that count as a style's own when reading (alt_fonts in styles.json): Courier
		# New for the chapter style, which is set in Courier Prime
		self.also = {s['font']: set(s.get('alt_fonts', ())) for s in self.kinds.values() if 'font' in s}
		self.store_picture = store_picture
		email = self.kinds['message']
		label = lambda key: re.escape(email[key].strip()) or r'(?!)'  # an empty label never matches
		# "From: ALICE" alone, or "From: ALICE   To: BOB" on one line; and "To: BOB" alone
		self.from_line = re.compile(rf"^\s*{label('from_label')}\s*(.*?)(?:\s+{label('to_label')}\s*(.*?))?\s*$", re.I | re.S)
		self.to_line = re.compile(rf"^\s*{label('to_label')}\s*(.*?)\s*$", re.I | re.S)
		# footnotes as the export writes them (see the top of this file), besides [keyword]s
		marker, label = numbered(self.notes_style['marker']), numbered(self.notes_style['label'])
		self.marker_key = re.compile(FOOTNOTE_KEY.pattern + (f'|{marker}' if marker else ''))
		self.numbered_label = re.compile(rf'^\t{label}\t\s*') if label else None

	def run(self, paragraphs):
		self.blocks, self.report = [], Report()
		self.paragraphs = paragraphs
		self.report.paragraphs = sum(1 for p in paragraphs if not p.blank)
		self.joinable = False  # may the next paragraph continue the block before it?
		self.markers = []  # (ID, keyword, paragraph) for each footnote marker, in order
		self.notes_at = notes_at = self.find_notes(paragraphs)
		self.table_end = 0  # the end of a table taken apart into paragraphs, once seen
		i = 0
		while i < notes_at:
			para = paragraphs[i]
			if para.cell is not None and i >= self.table_end:
				i = self.table(i)
			elif para.blank:
				self.blank(i)
				i += 1
			elif para.pictures:
				i = self.figure(i)
			elif self.is_dinkus(para):
				self.add({'type': 'dinkus'})
				i += 1
			elif self.is_email_header(para):
				i = self.email(i)
			else:
				i = self.text_block(i)
		self.footnotes(notes_at)
		return self.blocks, self.report

	# -- matching a paragraph to a style

	def is_font(self, font, wanted):
		"""Whether font is the wanted one, or one the styles accept in its place."""
		return font == wanted or font in self.also.get(wanted, ())

	def differences(self, para, kind):
		"""How para departs from a style: (penalty, [descriptions]). No penalty is an exact match."""
		style = self.kinds[kind]
		penalty, found = 0, []
		if not self.is_font(para.font, style['font']):
			penalty += 3
			found.append(f"font is {para.font}, not {style['font']}")
		if para.size != style['size']:
			penalty += 2
			found.append(f"size is {para.size:g}pt, not {style['size']:g}pt")
		wanted = 'centered' if style.get('align') == 'center' else 'left'
		if para.align != wanted:
			penalty += 2
			found.append(f'{para.align}, not {wanted}')
		for value, key, name in ((para.indent, 'indent_in', 'indent'), (para.first_line, 'first_line_in', 'first-line indent')):
			inches = style.get(key) or 0
			if abs(value - inches * TWIPS_PER_INCH) > INDENT_TOLERANCE:
				penalty += 1
				found.append(f'{name} is {value / TWIPS_PER_INCH:g}in, not {inches:g}in')
		for flag in ('bold', 'italic'):  # only where the style itself is bold or italic
			if style.get(flag) and not getattr(para, flag):
				penalty += 1
				found.append(f'not {flag}')
		return penalty, found

	def classify(self, para):
		"""(kind, 'matched' | 'fixed' | 'unknown', [differences from that kind])"""
		ranked = sorted((self.differences(para, kind) + (kind,) for kind in STYLE_NAMES), key=lambda r: r[0])
		penalty, found, kind = ranked[0]
		return kind, ('matched' if penalty == 0 else 'fixed' if penalty <= 2 and self.is_font(para.font, self.kinds[kind]['font']) else 'unknown'), found

	def is_dinkus(self, para):
		inked = set(para.text) - set(' \t\n\N{NO-BREAK SPACE}')
		return bool(inked) and inked <= DINKUS_CHARS and para.align == 'centered'

	def is_email_header(self, para):
		email = self.kinds['message']
		return para.font in (email.get('header_font'), email['font']) and bool(self.from_line.match(para.text)) \
			and bool(email['from_label'].strip())

	# -- inline formatting

	def inline(self, para, font, bold=False, italic=False, runs=None):
		"""A paragraph's text as (text, marks) runs, relative to the style it is going into."""
		out, strays = [], set()
		for run in self.find_markers(para, para.runs if runs is None else runs):
			if isinstance(run, str):  # a footnote marker's ID
				out.append((run, frozenset({'fnref'})))
				continue
			if not run.text:
				continue
			marks = set()
			if run.font == self.code_font and not self.is_font(font, self.code_font) and run.text.strip():
				marks.add('code')  # in the editor inline code carries no other formatting
			else:
				if run.bold and not bold:
					marks.add('b')
				if run.italic != bool(italic):
					marks.add('i')  # in an italic style, upright text is the emphasis
				if not self.is_font(run.font, font) and any(c.isalnum() for c in run.text):
					strays.add(run.font)
			marks = frozenset(marks if run.text.strip() else ())
			if out and out[-1][1] == marks:
				out[-1] = (out[-1][0] + run.text, marks)
			else:
				out.append((run.text, marks))
		for stray in sorted(strays):
			self.fixed(para, f'Some of the text was in {stray}; it is now in {font} like the rest.')
		# “‘ gets the thin space the editor gives it when typed, and spaces at the edges of
		# bold or italic text are made plain
		out = bookdoc.plain_edge_spaces(bookdoc.space_quotes(out))
		# the non-breaking hyphen of an exported T-junction becomes an ordinary one again: the
		# editor and the export keep such words together themselves
		return [(text if 'code' in marks else UNBROKEN_PREFIX.sub(r'\1-', text), marks) for text, marks in out]

	def code_runs(self, para):
		"""A code paragraph as runs: its text just as written, and its footnote markers."""
		return join_code([(run, frozenset({'fnref'})) if isinstance(run, str) else (run.text, frozenset())
			for run in self.find_markers(para, para.runs)])

	# -- footnotes

	def find_markers(self, para, runs):
		"""runs, with each superscript [keyword] (or marker as the export writes one) replaced
		by the ID of a new footnote marker."""
		out, i = [], 0
		while i < len(runs):
			if not (runs[i].superscript and runs[i].text):
				out.append(runs[i])
				i += 1
				continue
			group = [runs[i]]  # superscript runs in a row, read as one piece of text: "[", "foot", "]"
			i += 1
			while i < len(runs) and runs[i].superscript and runs[i].picture is None:
				group.append(runs[i])
				i += 1
			text, done = ''.join(run.text for run in group), 0
			for match in self.marker_key.finditer(text):
				if match.start() > done:
					out.append(replace(group[0], text=text[done:match.start()], superscript=False))
				marker = f'n{len(self.markers) + 1}'
				self.markers.append((marker, match.group(match.lastindex), para))  # (one group or the other)
				out.append(marker)
				done = match.end()
			if done < len(text):
				rest = text[done:]
				out.append(replace(group[0], text=rest, superscript=False))
				if rest.strip():
					self.fixed(para, f'The superscript "{rest.strip()}" is now ordinary text: only a superscript [keyword] becomes a footnote.')
		return out

	def note_start(self, text):
		"""(match, keyword) for a paragraph that starts a note: with [keyword], or with a label
		as the export writes one; else None. The match is of the label, to take off the text."""
		match = NOTE_LABEL.match(text) or (self.numbered_label and self.numbered_label.match(text))
		return (match, match.group(1)) if match else None

	def find_notes(self, paragraphs):
		"""Where the Footnotes heading is, or len(paragraphs) if there is none. A paragraph
		reading "Footnotes" counts only if a note comes after it."""
		heading = self.notes_style['heading'].strip().casefold()
		for i, para in enumerate(paragraphs):
			if para.text.strip().rstrip(':').strip().casefold() == heading and any(
					self.note_start(p.text) for p in paragraphs[i + 1:] if not p.blank):
				return i
		return len(paragraphs)

	def footnotes(self, start):
		"""The notes from paragraphs[start] (the heading) on, matched to the markers by keyword."""
		notes, order, strays, font = {}, [], [], self.notes_style['font']
		heading = self.paragraphs[start] if start < len(self.paragraphs) else None
		current = None
		for para in self.paragraphs[start + 1:]:
			if para.blank:
				self.report.blank_lines += 1
				continue
			start = self.note_start(para.text)
			if start:
				match, label = start
				key = label.casefold()
				runs = self.inline(para, font, runs=drop_chars(para.runs, match.end()))
				if key in notes:
					self.fixed(para, f'A second note labelled [{label}] was added to the end of the first.')
					notes[key]['paras'].append(runs)
				else:
					notes[key] = {'label': label, 'paras': [runs], 'para': para}
					order.append(key)
				current = notes[key]
			elif current:
				current['paras'].append(self.inline(para, font))  # the note goes on
			else:
				note = 'This is under Footnotes but does not start with a [keyword], so it belongs to no footnote.'
				strays.append({'type': 'body', 'note': note, 'runs': self.inline(para, para.font, para.bold, para.italic)})
				self.report.unknown.append(Issue(para.number, para.excerpt(), note))
		block, used = {'type': 'footnotes', 'notes': []}, set()
		for marker, label, para in self.markers:
			key = label.casefold()
			note = notes.get(key)
			if note is None:
				self.fixed(para, f'Footnote [{label}] has no note under Footnotes, so its note is empty.')
			elif key in used:
				self.fixed(para, f'Footnote [{label}] is used more than once; each use now has its own copy of the note.')
			used.add(key)
			block['notes'].append({'id': marker, 'paras': [list(runs) for runs in note['paras']] if note else [[]]})
		for key in order:
			if key not in used:
				note = notes[key]
				message = (f'Footnote [{note["label"]}] is not used anywhere in the text. Add a footnote where it '
					'belongs and move this text into it, or delete it.')
				first, *rest = note['paras']
				self.blocks.append({'type': 'body', 'note': message, 'runs': [(f'[{note["label"]}] ', frozenset())] + first})
				self.blocks += [{'type': 'body', 'runs': runs} for runs in rest]
				self.report.unknown.append(Issue(note['para'].number, note['para'].excerpt(), message))
		self.blocks += strays
		if block['notes']:
			self.blocks.append(block)
			# (said only if that changes them: not for footnotes already numbered, as exported ones are)
			if any(label != str(n) for n, (_, label, _) in enumerate(self.markers, 1)):
				renumbered = ', '.join(f'[{label}] is {n}' for n, (_, label, _) in enumerate(self.markers, 1))
				self.fixed(heading or self.markers[0][2], f'Footnotes are numbered in the order they appear: {renumbered}.')

	# -- building blocks

	def add(self, block):
		self.blocks.append(block)
		self.joinable = True

	def fixed(self, para, message):
		self.report.fixed.append(Issue(para.number, para.excerpt(), message))

	def blank(self, i):
		self.report.blank_lines += 1
		self.joinable = False
		before = next((p for p in reversed(self.paragraphs[:i]) if not p.blank), None)
		after = next((p for p in self.paragraphs[i + 1:] if not p.blank), None)
		follows_blank = i > 0 and self.paragraphs[i - 1].blank
		if before and after and not follows_blank and all(
				self.classify(p)[0] == 'body' and not p.pictures and not self.is_dinkus(p) for p in (before, after)):
			self.fixed(after, 'A blank line before this paragraph was removed. If it marked a scene break, add a dinkus.')

	def text_block(self, i):
		para = self.paragraphs[i]
		kind, verdict, found = self.classify(para)
		style = self.kinds[kind]
		if verdict == 'unknown' or (kind == 'message'):
			# Email text with no From line above it has nowhere to go either.
			why = (f'Was {para.describe()}.' if verdict == 'unknown' else
				'Looks like message text, but there is no From line above it.')
			note = f'{why} Closest style: {STYLE_NAMES[kind]}.'
			self.blocks.append({
				'type': 'body', 'note': note,
				'runs': self.inline(para, para.font, para.bold, para.italic)})
			self.joinable = False
			self.report.unknown.append(Issue(para.number, para.excerpt(), note))
			return i + 1
		if verdict == 'fixed':
			self.fixed(para, f"Imported as {STYLE_NAMES[kind]}, though it differed: {'; '.join(found)}.")
		last = self.blocks[-1] if self.blocks and self.joinable else None
		if kind == 'code':
			runs = self.code_runs(para)
			if last and last['type'] == 'code':  # a program typed as one paragraph per line
				last['runs'] = join_code([*last['runs'], ('\n', frozenset()), *runs])
			else:
				self.add({'type': 'code', 'runs': runs})
		elif kind == 'journal':
			runs = self.inline(para, style['font'])
			if last and last['type'] == 'journal':  # a blank line is what separates two entries
				last['blocks'].append({'type': 'body', 'runs': runs})
			else:
				self.add({'type': 'journal', 'style': None, 'blocks': [{'type': 'body', 'runs': runs}]})
		else:
			self.add({'type': kind, 'runs': self.inline(para, style['font'], style.get('bold'), style.get('italic'))})
		self.joinable = True
		return i + 1

	def email(self, i):
		paragraphs, style = self.paragraphs, self.kinds['message']
		head = paragraphs[i]
		sender, recipient = self.from_line.match(head.text).groups()
		i += 1
		if recipient is None and i < len(paragraphs) and self.to_line.match(paragraphs[i].text) \
				and paragraphs[i].font in (style.get('header_font'), style['font']):
			recipient = self.to_line.match(paragraphs[i].text).group(1)
			i += 1
		block = {
			'type': 'message',
			'from': [(sender, frozenset())] if sender else [],
			'to': [(recipient, frozenset())] if recipient else [],
			'paras': []}
		# the message's text: paragraphs in the message font, allowing blank lines between them
		while i < len(paragraphs):
			j = i
			while j < len(paragraphs) and paragraphs[j].blank:
				j += 1
			if j == len(paragraphs) or paragraphs[j].font != style['font'] or paragraphs[j].pictures \
					or self.is_email_header(paragraphs[j]):
				break
			self.report.blank_lines += j - i
			para = paragraphs[j]
			penalty, found = self.differences(para, 'message')
			if penalty:
				self.fixed(para, f"Imported as Message text, though it differed: {'; '.join(found)}.")
			block['paras'].append(self.inline(para, style['font']))
			i = j + 1
		if not block['paras']:
			block['paras'].append([])
		self.add(block)
		return i

	def figure(self, i):
		para, body = self.paragraphs[i], self.kinds['body']
		caption = self.inline(para, body['font']) if para.text.strip() else []
		i += 1
		# a centered line of body text straight after a lone picture is its caption
		if not caption and len(para.pictures) == 1 and i < len(self.paragraphs):
			after = self.paragraphs[i]
			if not after.blank and not after.pictures and after.cell is None and after.align == 'centered' \
					and (after.font, after.size) == (body['font'], body['size']) and not self.is_dinkus(after):
				caption = self.inline(after, body['font'])
				self.report.paragraphs -= 1  # picture and caption count as one
				i += 1
		last = len(para.pictures) - 1
		# several pictures in one paragraph sit side by side: a row
		self.add_pictures([self.picture(para, picture, caption if n == last else []) for n, picture in enumerate(para.pictures)])
		if para.align != 'centered':
			self.fixed(para, 'A picture that was not centered is now centered.')
		return i

	def picture(self, para, picture, caption):
		"""The block for an embedded picture, with its caption; or None for a picture in a format
		the editor can't show, which gets a paragraph saying so instead."""
		info = bookdoc.image_info(picture.data or b'')
		if not info:
			note = (f'A picture here could not be imported: it is in {picture.format or "an unknown"} format, '
				'and the editor takes PNG and JPEG. Add it again with the Picture button.')
			self.blocks.append({'type': 'body', 'note': note, 'runs': [('[picture]', frozenset())]})
			self.report.unknown.append(Issue(para.number, '[picture]', note))
			return None
		src = self.store_picture(picture.data, info[0]) if self.store_picture else 'images/(not saved)'
		# the size it was shown at in the RTF, if it says (in twips, and scaled by a percentage)
		width_in = None
		if picture.goal_width:
			width_in = round(picture.goal_width * (picture.scale_x or 100) / 100 / TWIPS_PER_INCH, 2)
		return {'type': 'figure', 'src': src, 'runs': caption, 'width_in': width_in}

	def add_pictures(self, figures):
		"""Pictures as a row of them, or for one, just that picture."""
		figures = [figure for figure in figures if figure]
		self.blocks.extend([{'type': 'figures', 'figures': figures}] if len(figures) > 1 else figures)
		self.joinable = False

	# -- tables

	def table(self, i):
		"""The table starting at paragraphs[i]. Pictures side by side as the export writes them
		(see picture_rows) become rows of pictures again, and the index after the table is
		returned. Any other table is left to be read a paragraph at a time: i is returned."""
		end = i
		while end < self.notes_at and self.paragraphs[end].cell is not None:
			end += 1
		rows = {}  # row -> column -> the cell's paragraphs
		for para in self.paragraphs[i:end]:
			row, column = para.cell
			rows.setdefault(row, {}).setdefault(column, []).append(para)
		rows = [[cells[column] for column in sorted(cells)] for _, cells in sorted(rows.items())]
		pairs = self.picture_rows(rows)
		if pairs is None:
			self.fixed(self.paragraphs[i], 'This was in a table, which the book has no style for: each of its cells is now a paragraph of its own.')
			self.table_end = end
			return i
		body = self.kinds['body']
		for pictures, captions in pairs:
			figures = []
			for (para, picture), cell in zip(pictures, captions):
				caption = []
				for k, line in enumerate(p for p in cell if not p.blank):
					caption += ([('\n', frozenset())] if k else []) + self.inline(line, body['font'])
					self.report.paragraphs -= 1  # picture and caption count as one
				figures.append(self.picture(para, picture, caption))
			self.add_pictures(figures)
		return end

	@staticmethod
	def picture_rows(rows):
		"""[(pictures, captions)] for table rows that are each a picture in every cell, maybe
		followed by a row of their captions: (paragraph, picture) for each picture, and each
		caption cell's paragraphs. None if the rows are anything else."""
		def lone_picture(cell):
			inked = [para for para in cell if not para.blank]
			if len(inked) == 1 and len(inked[0].pictures) == 1 and not inked[0].text.strip():
				return inked[0], inked[0].pictures[0]
			return None
		pairs, k = [], 0
		while k < len(rows):
			pictures = [lone_picture(cell) for cell in rows[k]]
			if not all(pictures):
				return None
			k += 1
			captions = [[] for _ in pictures]
			if k < len(rows) and len(rows[k]) == len(pictures) and not any(para.pictures for cell in rows[k] for para in cell):
				captions = rows[k]
				k += 1
			pairs.append((pictures, captions))
		return pairs


def import_rtf(path, styles=None, store_picture=None):
	"""Read an RTF file. Returns (blocks, Report); see Importer."""
	return Importer(styles, store_picture).run(read_paragraphs(path))


# ---------------------------------------------------------------- command line

def print_report(name, report, out=sys.stdout):
	print(f'{name}: {report.summary()}', file=out)
	for title, issues in (('Need a style', report.unknown), ('Normalised', report.fixed)):
		if issues:
			print(f'  {title}:', file=out)
		for issue in issues:
			print(f'    paragraph {issue.number}: "{issue.text}"', file=out)
			print(f'      {issue.message}', file=out)
	if report.blank_lines:
		print(f"  {report.blank_lines} blank line{'' if report.blank_lines == 1 else 's'} dropped (spacing is automatic).", file=out)


def main(argv=None):
	parser = argparse.ArgumentParser(description='Import RTF documents into the book editor, or check them against its styles.')
	parser.add_argument('paths', nargs='+', help='.rtf files, or folders of them')
	parser.add_argument('--check', action='store_true', help='report only; write nothing')
	parser.add_argument('--out', help='folder to write the .html files to (default: next to each .rtf)')
	parser.add_argument('--force', action='store_true', help='overwrite .html files that already exist')
	args = parser.parse_args(argv)
	sys.stdout.reconfigure(encoding='utf-8', errors='replace')

	files = []
	for path in map(Path, args.paths):
		files += sorted(path.glob('*.rtf')) if path.is_dir() else [path]
	if not files:
		sys.exit('no .rtf files found')
	clean = True
	for source in files:
		folder = Path(args.out) if args.out else source.parent
		target = folder / (source.stem + '.html')
		if not args.check and target.exists() and not args.force:
			print(f'{source.name}: skipped, {target} already exists (use --force to replace it)')
			clean = False
			continue
		store = None if args.check else (
			lambda data, kind: 'images/' + bookdoc.store_image(folder / 'images', source.stem, data))
		try:
			blocks, report = import_rtf(source, store_picture=store)
		except Exception as error:  # a file the parser can't read shouldn't stop the others
			print(f'{source.name}: could not be read ({type(error).__name__}: {error})')
			clean = False
			continue
		print_report(source.name, report)
		clean = clean and not report.unknown
		if not args.check:
			folder.mkdir(parents=True, exist_ok=True)
			target.write_text(
				bookdoc.document_html(blocks, source.stem, base_dir=folder), encoding='utf-8', newline='\n')
			print(f'  wrote {target}')
	return 0 if clean else 1


if __name__ == '__main__':
	sys.exit(main())
