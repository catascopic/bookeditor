"""The RTF export."""
from .styles import load_styles
from .typography import SHORT_PREFIX_HYPHEN
from .format import parse_document
from .export import _Builder, _twips_in, _twips_pt


def _escape_text(text: str) -> str:
	"""_escape, with the hyphen of a T-junction made non-breaking."""
	out, done = [], 0
	for match in SHORT_PREFIX_HYPHEN.finditer(text):
		hyphen = match.end(1)
		out.append(_escape(text[done:hyphen]) + '\\_')
		done = hyphen + 1
	return ''.join(out) + _escape(text[done:])


# ---------------------------------------------------------------- RTF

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


class _RtfBuilder(_Builder):
	HAIRLINE = 20  # twips: the border of a box on its own background

	def __init__(self, styles, base_dir=None, senders=()):
		super().__init__(styles, base_dir, senders)
		self.fonts = []
		self.colors = []

	def color(self, color):
		"""Index of a #rrggbb color in the RTF color table (which counts from 1; 0 is 'automatic')."""
		if color not in self.colors:
			self.colors.append(color)
		return self.colors.index(color) + 1

	def font(self, name):
		if name not in self.fonts:
			self.fonts.append(name)
		return self.fonts.index(name)

	def runs(self, runs, style, typeset=True, look=None):
		"""RTF for runs of text. typeset=False is for code, which goes out exactly as written.
		(look is on the paragraph: see paragraph.)"""
		parts = []
		inline_code = self.styles['inline_code']
		for text, marks in self.typeset(runs, typeset):
			if 'fnref' in marks:
				# plain text rather than a link to the note: the RTF parser behind the importer
				# reads link text without its formatting, so a linked marker wouldn't come back as one
				parts.append(f'{{\\super {_escape(self.marker_text(text))}}}')
				continue
			codes = ''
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

	def label(self, text, style, look=None, font=None, bold=False):
		color = (look or {}).get('color')
		codes = (f'\\f{self.font(font)}' if font else '') + ('\\b' if bold else '') + (f'\\cf{self.color(color)}' if color else '')
		return f'{{{codes} {_escape(text)}}}' if codes else _escape(text)

	def paragraph(self, style, content, before=0, after=0, look=None, keep_next=None, keep_lines=False,
			page_break=False, box=None, fill=None, tab_stop=None, in_cell=False):
		look = look or {}
		bold = style.get('bold') if look.get('bold') is None else look['bold']
		codes = ['\\pard']
		if style.get('keep_with_next') if keep_next is None else keep_next:
			codes.append('\\keepn')
		if keep_lines:
			codes.append('\\keep')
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
		if in_cell:
			codes.append('\\intbl')
		if page_break:
			codes.append('\\pagebb')
		if tab_stop is not None:
			codes.append(f'\\tqr\\tx{tab_stop}')
		if box:
			color, width, gap = box
			ink, width = self.color(color), self.HAIRLINE if width is None else _twips_pt(width)
			codes.append(''.join(f'\\brdr{side}\\brdrs\\brdrw{width}\\brsp{_twips_pt(gap)}\\brdrcf{ink}' for side in 'tlbr'))
		if fill:
			codes.append(f'\\cbpat{self.color(fill)}')
		codes.append('\\sl240\\slmult1')
		if style.get('align') == 'center':
			codes.append('\\qc')
		codes.append(f"\\plain\\f{self.font(look.get('font') or style['font'])}\\fs{round(style['size'] * 2)}")
		if bold:
			codes.append('\\b')
		if style.get('italic'):
			codes.append('\\i')
		if look.get('color'):
			codes.append(f"\\cf{self.color(look['color'])}")
		end = '\\cell' if in_cell else '\\par'
		return f"{''.join(codes)} {content}{end}\n"

	def picture_markup(self, data, info, width_in, height_in):
		kind, width, height = info
		digits = data.hex()
		lines = '\n'.join(digits[i:i + 128] for i in range(0, len(digits), 128))
		return (
			f'{{\\pict\\{kind}blip\\picw{width}\\pich{height}'
			f'\\picwgoal{_twips_in(width_in)}\\pichgoal{_twips_in(height_in)}\n{lines}}}')

	def table(self, widths, gap, rows):
		out = []
		for align, cells in rows:
			edges, x, vertical = [], 0, {'bottom': 'alb', 'top': 'alt'}[align]
			for width in widths:
				x += _twips_in(width + gap)
				edges.append(f'\\clvert{vertical}\\cellx{x}')
			out.append(f"\\trowd\\trqc\\trgaph{_twips_in(gap / 2)}\\trkeep{''.join(edges)}\n")
			out += [self.paragraph(**cell, in_cell=True) for cell in cells]
			out.append('\\row\n')
		return ''.join(out)

	def finish(self):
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


def to_rtf(blocks: list[dict], styles=None, base_dir=None, senders=()) -> str:
	"""base_dir is the folder the document lives in; pictures are found relative to it.
	senders is the document's table of message colors."""
	return _RtfBuilder(styles or load_styles(), base_dir, senders).document(blocks)


def html_to_rtf(html: str, styles=None, base_dir=None) -> str:
	blocks, senders = parse_document(html)
	return to_rtf(blocks, styles, base_dir, senders or [])
