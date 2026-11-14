"""The document as one page that stands alone, for printing or saving as PDF."""
import base64
import html as htmllib
import re
from pathlib import Path

from .styles import load_styles
from .pictures import IMAGE_SRC_RE, image_info
from .format import BOOK_CSS_HREF, editor_text, wrap_document
from .css import book_css


# ---------------------------------------------------------------- printable page
#
# The document as one page that stands alone, for printing or saving as PDF: book.css (the
# same look the editor has, from styles.json), the fonts and pictures inside it, and print
# rules for the page size, margins and page breaks.

FONTS_DIR = Path(__file__).parent.parent / 'vendor' / 'fonts'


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


def printable_html(document: str, base_dir, styles=None, fallback_title='', print_now=False, senders=()) -> str:
	"""A saved document as a page that stands alone. base_dir is the document's folder, senders its
	table of email colors. print_now opens the print dialog once it has loaded."""
	styles = styles or load_styles()
	base_dir = Path(base_dir)
	html = wrap_document(editor_text(document, senders), fallback_title=fallback_title, base_dir=base_dir, strict=False)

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
	css = _embedded_fonts() + book_css(styles) + _print_css(styles['page'])
	html = html.replace(f'<link rel="stylesheet" href="{BOOK_CSS_HREF}">', f'<style>\n{css}</style>')
	if print_now:
		html = html.replace('</body>', '<script>addEventListener("load", () => print())</script>\n</body>')
	return html
