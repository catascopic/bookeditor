"""The layout the word-processor exports (RTF, .docx) share: see _Builder."""
from pathlib import Path

from .styles import journal_style, sender_key, star_color, text_color_on
from .typography import plain_edge_spaces, space_quotes
from .pictures import load_picture, picture_width, row_widths
from .format import _plain


# ---------------------------------------------------------------- blocks -> word-processor files
#
# The RTF and .docx exports lay a document out the same way, in _Builder: the paragraphs,
# their spacing, what is kept together on a page, the boxes, the pictures and the footnotes.
# Each format's builder only writes those down in its own markup.

def _twips_in(inches):
	return round((inches or 0) * 1440)


def _twips_pt(points):
	return round((points or 0) * 20)


def footnote_text(template: str, number) -> str:
	"""A footnote's marker or label from its template in styles.json ("[{n}]" -> "[3]")."""
	return template.replace('{n}', str(number))


class _Builder:
	"""A document's blocks laid out as the paragraphs of a word-processor file.

	This decides what the paragraphs are and how they sit: their styles, the space between them
	(see add), what is kept together on one page, the boxes round messages, journal entries and code,
	pictures alone and side by side, and the footnotes. A box is kept on one page if it fits
	(its paragraphs keep with the next and aren't split); one longer than a page runs on.

	Each format's builder writes it down, with:

		runs(runs, style, typeset, look)          text with its bold, italic, code and markers
		label(text, style, look, font, bold)      plain text: a label, a heading, a tab
		paragraph(style, content, before, after, look, **layout)    one paragraph's markup
		picture_markup(data, info, width_in, height_in)
		table(widths, gap, rows)                  a borderless table: rows of (align, [cells])
		finish()                                  the whole file

	look is formatting for a whole paragraph (font, bold, color), which each format puts where
	it belongs: RTF on the paragraph, .docx on each run. layout is keep_next, keep_lines,
	page_break, box (color, border width in points or None for a hairline, padding in
	points), fill (a background color) and tab_stop (in twips, right-aligned).
	"""

	def __init__(self, styles, base_dir=None, senders=()):
		self.base_dir = Path(base_dir) if base_dir else None
		self.styles = styles
		self.blocks = styles['blocks']
		self.senders = {sender_key(s['name']): s['color'] for s in senders}
		self.out = []
		self.space_above = 0  # the space after the paragraph written last, in points
		self.footnotes = {}  # footnote ID -> number, filled in as the markers are written

	def document(self, blocks):
		for block in blocks:
			self.block(block)
		return self.finish()

	# -- what every format uses

	def spacing(self, before, after):
		"""The space to ask for before a paragraph. Space between two blocks is the larger of the
		first one's "after" and the second one's "before", not their sum; word processors add
		them, so only the difference is asked for."""
		before = max(0, (before or 0) - self.space_above)
		self.space_above = after or 0
		return before

	def add(self, style, content, before=0, after=0, look=None, **layout):
		self.out.append(self.paragraph(style, content, self.spacing(before, after), after, look, **layout))

	@staticmethod
	def typeset(runs, typeset=True):
		"""runs as they are written: with quotes spaced and edge spaces plain, except in code."""
		return plain_edge_spaces(space_quotes(runs)) if typeset else runs

	def marker_text(self, marker):
		"""A footnote marker's text ("[3]"); footnotes are numbered as their markers are written."""
		number = self.footnotes.setdefault(marker, len(self.footnotes) + 1)
		return footnote_text(self.blocks['footnotes']['marker'], number)

	@staticmethod
	def captioned(runs):
		return any(text.strip() for text, _ in runs)

	def caption_style(self, held_in=True):
		"""Captions are centered, in the body's font; held in from both margins, except in a row."""
		figure, body = self.blocks['figure'], self.blocks['body']
		style = {'font': body['font'], 'size': body['size'], 'bold': body.get('bold'), 'italic': body.get('italic'), 'align': 'center'}
		if held_in:
			style.update(indent_in=figure.get('indent_in'), right_indent_in=figure.get('indent_in'))
		return style

	def picture(self, src, text_style, chosen_in=None):
		"""A picture at the width chosen for it (see picture_width), or a note that it's missing."""
		data, info = load_picture(self.base_dir, src)
		if not info:
			return self.label(f'[missing picture: {src}]', text_style)
		width_in = picture_width(info[1], chosen_in, self.styles)
		return self.picture_markup(data, info, width_in, width_in * info[2] / info[1])

	# -- the blocks

	def block(self, block):
		kind = block['type']
		if kind == 'figure':
			return self.figure(block)
		if kind == 'figures':
			return self.row(block)
		if kind == 'footnotes':
			return self.notes(block)
		if kind == 'journal':
			return self.journal(block)
		style = self.blocks[kind]
		before, after = style.get('space_before'), style.get('space_after')
		if kind == 'dinkus':
			symbol = style.get('symbol_font') or style['font']
			self.add(style, ''.join(self.label(c, style, font=None if c == ' ' else symbol) for c in style['text']), before, after)
		elif kind == 'message':
			self.message(block, style)
		elif kind == 'suspects':
			self.suspects(block, style)
		elif kind == 'code':
			self.add(style, self.runs(block['runs'], style, typeset=False), before, after, keep_lines=True, **self.shading(style))
		else:
			self.add(style, self.runs(block['runs'], style), before, after)

	def shading(self, style):
		"""A box on its own background (journal entries, code, suspect lists), made as for messages: a hairline border in
		the background's color round every paragraph, the box's padding as the gap, and the
		paragraph shaded."""
		if not style.get('background'):
			return {}
		layout = {'box': (style['background'], None, style.get('box_padding')), 'fill': style['background']}
		if style.get('color'):
			layout['look'] = {'color': style['color']}
		return layout

	def container(self, style, lines, first_before, look=None, **layout):
		"""The lines of a message or journal entry, each (runs, its style, the space under it), with
		the block's own space at the ends."""
		for i, (runs, line_style, gap) in enumerate(lines):
			last = i == len(lines) - 1
			self.add(
				line_style, self.runs(runs, line_style, look=look), first_before if i == 0 else 0,
				style.get('space_after') if last else gap, look, keep_next=not last, keep_lines=True, **layout)

	def journal(self, block):
		"""A journal entry, in its style (journal's, or the one it names: see journal_style): its
		paragraphs, headers and subheaders spaced apart, but a subheader straight under a header."""
		style = journal_style(self.styles, block.get('style'))
		inner = block['blocks'] or [{'type': 'body', 'runs': []}]
		lines = []
		for i, part in enumerate(inner):
			under = inner[i + 1]['type'] if i + 1 < len(inner) else None
			gap = 0 if part['type'] == 'chapter' and under == 'section' else style.get('para_spacing')
			lines.append((part['runs'], self.head_style(style, part['type']), gap))
		self.container(style, lines, first_before=style.get('space_before'), **self.shading(style))

	@staticmethod
	def head_style(style, kind):
		"""The style of a line of a journal entry: a header bold and a subheader italic (as the
		entry's style says), both aligned as heading_align; a paragraph as the entry."""
		align = {'align': style.get('heading_align', 'center')}
		if kind == 'chapter':
			return {**style, **align, 'bold': style.get('heading_bold', True)}
		if kind == 'section':
			return {**style, **align, 'italic': style.get('subheading_italic', True)}
		return style

	def suspects(self, block, style):
		"""A suspect list: each suspect's name, with their stars after it, and what is said of them.
		Each suspect is kept together on a page, if it fits. With a background, the list is a box
		on it, as a journal entry is."""
		shade = self.shading(style)
		name_style = {**style, 'bold': style.get('name_bold', True)}
		symbol = style.get('symbol_font') or style['font']
		suspects = block['suspects']
		for s, suspect in enumerate(suspects):
			end = style.get('space_after') if s == len(suspects) - 1 else 0
			paras = suspect['paras']
			# in the level's color, or the list's (which Word wants given on the stars themselves)
			star_look = {'color': star_color(style, suspect['level']) or style.get('color')}
			stars = self.label(' ', name_style) + self.label(style.get('star', '★') * suspect['level'], name_style, star_look, font=symbol)
			self.add(
				name_style, self.runs(suspect['name'], name_style) + stars,
				style.get('space_before') if s == 0 else style.get('suspect_spacing'),
				style.get('name_gap', 0) if paras else end, keep_next=bool(paras), keep_lines=True, **shade)
			for i, runs in enumerate(paras):
				last = i == len(paras) - 1
				self.add(
					style, self.runs(runs, style), 0, end if last else style.get('para_spacing'),
					keep_next=not last, keep_lines=True, **shade)

	def message(self, block, style):
		"""A box in the sender's color, with From and To on a band of that color across the top.

		Neither format has boxes as such: each paragraph gets the same border on all four sides,
		and word processors that honor paragraph borders (Word and Docs do) join neighbors
		that share one into one box.
		"""
		color = self.senders.get(sender_key(_plain(block['from']))) or style.get('default_color') or '#000000'
		box = (color, style.get('border_width', 1), style.get('box_padding'))
		look = {'font': style.get('header_font') or style['font'], 'bold': style.get('header_bold'), 'color': text_color_on(color)}
		header = (
			self.label(style['from_label'], style, look) + self.runs(block['from'], style, look=look)
			+ self.label(style['to_label'], style, look) + self.runs(block['to'], style, look=look))
		self.add(style, header, style.get('space_before'), 0, look, keep_next=True, keep_lines=True, box=box, fill=color)
		lines = [(runs, style, style.get('para_spacing')) for runs in block['paras']]
		self.container(style, lines, first_before=0, box=box)

	def figure(self, block):
		style, text = self.blocks['figure'], self.caption_style()
		captioned = self.captioned(block['runs'])
		self.add(  # the picture may use the whole column; the caption is held in
			{**text, 'indent_in': 0, 'right_indent_in': 0}, self.picture(block['src'], text, block.get('width_in')),
			style.get('space_before'), style.get('caption_gap') if captioned else style.get('space_after'),
			keep_next=captioned, keep_lines=True)
		if captioned:
			self.add(text, self.runs(block['runs'], text), after=style.get('space_after'))

	def row(self, block):
		"""Pictures side by side: a table without borders, centered and kept on one page. Its first
		row holds the pictures, standing on one bottom edge; its second, their captions, starting
		on one line."""
		style, text = self.blocks['figure'], self.caption_style(held_in=False)
		figures = block['figures']
		widths = row_widths(figures, self.base_dir, self.styles)
		captioned = any(self.captioned(figure['runs']) for figure in figures)
		before = self.spacing(style.get('space_before'), style.get('space_after'))
		rows = [('bottom', [
			dict(
				style=text, content=self.picture(figure['src'], text, width), before=before,
				after=style.get('caption_gap') if captioned else style.get('space_after'), keep_next=captioned, keep_lines=True)
			for figure, width in zip(figures, widths)])]
		if captioned:
			rows.append(('top', [
				dict(style=text, content=self.runs(figure['runs'], text), before=0, after=style.get('space_after'))
				for figure in figures]))
		self.out.append(self.table(widths, style.get('row_gap_in', 0.25), rows))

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
		look = {'bold': style.get('heading_bold')}
		self.add(
			{**style, 'indent_in': 0}, self.label(style['heading'], style, look), style.get('space_before'),
			style.get('space_after'), look, keep_next=True, page_break=True)
		hang = style.get('indent_in') or 0
		stop = max(0, _twips_in(hang) - 100)  # a little short of the text
		for number, note in notes:
			paras = note['paras'] or [[]]
			for i, runs in enumerate(paras):
				last = i == len(paras) - 1
				after = style.get('space_after') if last else style.get('para_spacing')
				if i == 0:
					label = (
						self.label('\t', style) + self.label(footnote_text(style['label'], number), style, bold=style.get('label_bold'))
						+ self.label('\t', style))
					self.add({**style, 'first_line_in': -hang}, label + self.runs(runs, style), after=after, keep_next=not last, tab_stop=stop)
				else:
					self.add(style, self.runs(runs, style), after=after, keep_next=not last)
