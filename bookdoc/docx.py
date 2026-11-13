"""The .docx export, for Google Docs."""
import html as htmllib
import io
import re
import zipfile

from .styles import load_styles
from .typography import SHORT_PREFIX_HYPHEN
from .format import parse_document
from .export import _Builder, _twips_in, _twips_pt


# ---------------------------------------------------------------- DOCX
#
# Word's .docx, for Google Docs, which turns one into a Doc more faithfully than any other
# format it reads (fonts, indents, borders, shading, pictures), written as WordprocessingML.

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


class _DocxBuilder(_Builder):
	HAIRLINE = 0.75  # points: the border of a box on its own background

	def __init__(self, styles, base_dir=None, senders=()):
		super().__init__(styles, base_dir, senders)
		self.media = []  # (file name, bytes) of the pictures

	# -- text

	def xml_text(self, text, keep_hyphens=False):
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

	def runs(self, runs, style, typeset=True, look=None):
		"""Runs of text. typeset=False is for code, which goes out exactly as written."""
		look = look or {}
		font = look.get('font') or style['font']
		bold = style.get('bold') if look.get('bold') is None else look['bold']
		color = look.get('color') or style.get('color')
		inline_code = self.styles['inline_code']
		out = []
		for text, marks in self.typeset(runs, typeset):
			if 'fnref' in marks:
				out.append(self.run(
					self.xml_text(self.marker_text(text), True), font, style['size'], bold, style.get('italic'), color, True))
				continue
			code = 'code' in marks
			out.append(self.run(
				self.xml_text(text, keep_hyphens=code or not typeset),
				inline_code['font'] if code else font, style['size'],
				bold=bold or 'b' in marks or (code and inline_code.get('bold')),
				italic=bool(style.get('italic')) != ('i' in marks),  # emphasis inside italic text goes upright
				color=color))
		return ''.join(out)

	def label(self, text, style, look=None, font=None, bold=False):
		look = look or {}
		return self.run(
			self.xml_text(text, True), font or look.get('font') or style['font'], style['size'],
			bold or bool(look.get('bold')), False, look.get('color'))

	# -- paragraphs

	def paragraph(self, style, content, before=0, after=0, look=None, keep_next=None, keep_lines=False,
			page_break=False, box=None, fill=None, tab_stop=None):
		"""A <w:p>, with its spacing as given. (look is on the runs: see runs and label.)"""
		props = []  # in the order the format requires
		if style.get('keep_with_next') if keep_next is None else keep_next:
			props.append('<w:keepNext/>')
		if keep_lines:
			props.append('<w:keepLines/>')
		if page_break:
			props.append('<w:pageBreakBefore/>')
		if box:
			props.append(self.borders(*box))
		if fill:
			props.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{_hex(fill)}"/>')
		if tab_stop is not None:
			props.append(f'<w:tabs><w:tab w:val="right" w:pos="{tab_stop}"/></w:tabs>')
		props.append(f'<w:spacing w:before="{_twips_pt(before)}" w:after="{_twips_pt(after)}" w:line="240" w:lineRule="auto"/>')
		first = style.get('first_line_in')
		indent = f'w:left="{_twips_in(style.get("indent_in"))}" w:right="{_twips_in(style.get("right_indent_in"))}"'
		if first:
			indent += f' w:hanging="{_twips_in(-first)}"' if first < 0 else f' w:firstLine="{_twips_in(first)}"'
		props.append(f'<w:ind {indent}/>')
		if style.get('align') == 'center':
			props.append('<w:jc w:val="center"/>')
		return f'<w:p><w:pPr>{"".join(props)}</w:pPr>{content}</w:p>'

	def borders(self, color, width_pt, gap_pt):
		"""The same border on all four sides: Word and Docs join neighbours that share it into one box."""
		width_pt = self.HAIRLINE if width_pt is None else width_pt
		size, gap = max(2, round((width_pt or 0) * 8)), min(31, round(gap_pt or 0))
		sides = ''.join(
			f'<w:{side} w:val="single" w:sz="{size}" w:space="{gap}" w:color="{_hex(color)}"/>'
			for side in ('top', 'left', 'bottom', 'right'))
		return f'<w:pBdr>{sides}</w:pBdr>'

	def picture_markup(self, data, info, width_in, height_in):
		kind = info[0]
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

	def table(self, widths, gap, rows):
		# (as Google Docs itself does pictures side by side)
		def cell(width, align, paragraph):
			return (
				f'<w:tc><w:tcPr><w:tcW w:w="{_twips_in(width + gap)}" w:type="dxa"/>'
				f'<w:vAlign w:val="{align}"/></w:tcPr>{paragraph}</w:tc>')
		body = ''.join(
			'<w:tr><w:trPr><w:cantSplit/></w:trPr>'
			+ ''.join(cell(width, align, self.paragraph(**each)) for width, each in zip(widths, cells)) + '</w:tr>'
			for align, cells in rows)
		none = ''.join(f'<w:{side} w:val="nil"/>' for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'))
		half = _twips_in(gap / 2)
		grid = ''.join(f'<w:gridCol w:w="{_twips_in(width + gap)}"/>' for width in widths)
		return (
			f'<w:tbl><w:tblPr><w:tblW w:w="{sum(_twips_in(w + gap) for w in widths)}" w:type="dxa"/>'
			f'<w:jc w:val="center"/><w:tblBorders>{none}</w:tblBorders><w:tblLayout w:type="fixed"/>'
			f'<w:tblCellMar><w:left w:w="{half}" w:type="dxa"/><w:right w:w="{half}" w:type="dxa"/></w:tblCellMar>'
			f'</w:tblPr><w:tblGrid>{grid}</w:tblGrid>{body}</w:tbl>')

	# -- the file

	def finish(self) -> bytes:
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


def to_docx(blocks: list[dict], styles=None, base_dir=None, senders=()) -> bytes:
	"""base_dir is the folder the document lives in; pictures are found relative to it.
	senders is the document's table of email colours."""
	return _DocxBuilder(styles or load_styles(), base_dir, senders).document(blocks)


def html_to_docx(html: str, styles=None, base_dir=None) -> bytes:
	blocks, senders = parse_document(html)
	return to_docx(blocks, styles, base_dir, senders or [])
