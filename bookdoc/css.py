"""The look of every block type as CSS: the editor's (/styles.css) and book.css, which the
editor writes beside the documents so they read the same opened from disk.
"""
from .styles import column_width, journal_styles, load_styles, sender_key, star_color, text_color_on


# ---------------------------------------------------------------- styles -> CSS

def _generic(font):
	lowered = font.lower()
	if 'mono' in lowered or 'courier' in lowered:
		return 'monospace'
	return 'sans-serif' if 'sans' in lowered else 'serif'


def _family(font, alt_fonts=()):
	"""A font-family list: the font, the other fonts that stand in for it (alt_fonts in
	styles.json), then the generic family."""
	return ', '.join([f'"{name}"' for name in (font, *alt_fonts)] + [_generic(font)])


def _css_text(style, font=None, bold=None):
	bold = style.get('bold') if bold is None else bold
	return (
		f"font-family: {_family(font or style['font'], () if font else style.get('alt_fonts', ()))}; font-size: {style['size']}pt; "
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
	# (a "<" as \3c, so a name can never close the <style> a document holds these in)
	return '"' + text.replace('\\', '\\\\').replace('"', '\\"').replace('<', '\\3c ') + '"'


def to_css(styles=None, root='.ProseMirror', chrome=True) -> str:
	"""The look of every block type, as CSS.

	root is the element holding the blocks: the editor's text area, or <body> for book.css.
	chrome adds the rules for the editor's own page and toolbar.
	"""
	styles = styles or load_styles()
	b = styles['blocks']
	rules = [f".page {{ width: {column_width(styles)}in; padding: {styles['page']['margin_in']}in; }}"] if chrome else []
	# (the text's own headers and paragraphs: those in a journal entry take the entry's style)
	for selector, kind in (('> h1', 'chapter'), ('> h2', 'section'), ('> p', 'body'), ('hr', 'dinkus')):
		rules.append(f'{root} {selector} {{ {_css_text(b[kind])}{_css_box(b[kind])}}}')
	rules.append(f"{root} hr::before {{ content: {_css_string(b['dinkus']['text'])}; }}")
	rules.append(f"{root} > h2 em {{ font-style: {'normal' if b['section'].get('italic') else 'italic'}; }}")
	inline_code = styles['inline_code']
	inline_code_css = f"font-family: {_family(inline_code['font'])}; font-weight: {'bold' if inline_code.get('bold') else 'inherit'};"
	rules.append(f"{root} :not(pre) > code {{ {inline_code_css} }}")
	# A journal entry, in its style: journal's, or one like it that the entry names (data-style).
	# Its lines are spaced apart, but a subheader sits straight under a header.
	for name in journal_styles(styles):
		s = b[name]
		box = f'{root} div.journal' + ('' if name == 'journal' else f'[data-style={_css_string(name)}]')
		align = s.get('heading_align', 'center')
		subheading_italic = s.get('subheading_italic', True)
		rules.append(f'{box} {{ {_css_text(s)}{_css_shaded(s)}}}')
		rules.append(f"{box} > * {{ margin: 0 0 {s.get('para_spacing', 0)}pt; padding: 0; text-indent: 0; }}")
		rules.append(f'{box} > :last-child {{ margin-bottom: 0; }}')
		rules.append(f'{box} > h1:has(+ h2) {{ margin-bottom: 0; }}')
		rules.append(
			f"{box} > h1 {{ font: inherit; font-weight: {'bold' if s.get('heading_bold', True) else 'normal'}; text-align: {align}; }}")
		rules.append(
			f"{box} > h2 {{ font: inherit; font-style: {'italic' if subheading_italic else 'normal'}; text-align: {align}; }}")
		rules.append(f"{box} > h2 em {{ font-style: {'normal' if subheading_italic else 'italic'}; }}")
	rules.append(f"{root} pre {{ {_css_text(b['code'])}{_css_shaded(b['code'])}}}")
	# a suspect list: each name bold, with its stars (in the editor, stars to click: see boxes.js)
	s = b['suspects']
	# (on a background of its own, if it has one, as a journal entry is)
	box = _css_shaded(s) if s.get('background') else f"{_css_box(s)}text-indent: 0; padding-right: {s.get('right_indent_in', 0)}in; "
	rules.append(f"{root} div.suspects {{ {_css_text(s)}{box}}}")
	rules.append(f"{root} div.suspect + div.suspect {{ margin-top: {s.get('suspect_spacing', 0)}pt; }}")
	rules.append(f"{root} div.suspect > .suspect-name {{ font-weight: {'bold' if s.get('name_bold', True) else 'normal'}; margin-bottom: {s.get('name_gap', 0)}pt; }}")
	rules.append(f"{root} div.suspect > p + p {{ margin-top: {s.get('para_spacing', 0)}pt; }}")
	if not chrome:
		symbol = _family(s.get('symbol_font') or s['font'])
		for level in range(1, 6):
			color = star_color(s, level)
			rules.append(
				f"{root} div.suspect[data-level=\"{level}\"] > .suspect-name::after {{ content: {_css_string(' ' + s.get('star', '★') * level)}; "
				f"font-family: {symbol};{f' color: {color};' if color else ''} }}")
	else:
		# The editor draws the stars itself (boxes.js): a suspect's in --star-color, and while the
		# pointer is on a star, the stars up to it in that level's, --star-color-1 to 5 (app.css).
		colors = {level: star_color(s, level) for level in range(1, 6)}
		for level, color in colors.items():
			if color:
				rules.append(f'{root} div.suspect[data-level="{level}"] {{ --star-color: {color}; }}')
		if any(colors.values()):
			rules.append(f"{root} .suspect-stars {{ {' '.join(f'--star-color-{level}: {color};' for level, color in colors.items() if color)} }}")
	# A message is a box in the sender's color. The editor sets --sender and --sender-text on
	# each message from its From line; without them the default color applies.
	e = b['message']
	pad = f"{e.get('box_padding', 0)}pt"
	default = e.get('default_color', '#000000')
	sender, sender_text = f'var(--sender, {default})', f'var(--sender-text, {text_color_on(default)})'
	rules.append(
		f"{root} div.message {{ {_css_text(e)}text-indent: 0; "
		f"margin: {e.get('space_before', 0)}pt {e.get('right_indent_in', 0)}in {e.get('space_after', 0)}pt {e.get('indent_in', 0)}in; "
		f"border: {e.get('border_width', 1)}pt solid {sender}; padding-bottom: {pad}; }}")
	rules.append(f"{root} div.message > p {{ margin: 0 {pad} {e.get('para_spacing', 0)}pt; }}")
	rules.append(f'{root} div.message > .message-to + p {{ margin-top: {pad}; }}')
	rules.append(f'{root} div.message > p:last-child {{ margin-bottom: 0; }}')
	rules.append(
		f"{root} .message-from, {root} .message-to {{ {_css_text(e, e.get('header_font'), e.get('header_bold'))}"
		f"background: {sender}; color: {sender_text}; padding: 3pt {pad}; }}")
	# From and To sit side by side as one band: two columns, with the paragraphs below spanning both
	rules.append(f'{root} div.message {{ display: grid; grid-template-columns: auto 1fr; }}')
	rules.append(f'{root} div.message > p {{ grid-column: 1 / -1; }}')
	# a sliver of room after From, so the To band can't cover the cursor at the end of it
	rules.append(f'{root} .message-from {{ padding-right: 2px; }}')
	rules.append(f'{root} .message-to {{ padding-left: 0; }}')
	rules.append(f"{root} .message-from::before {{ content: {_css_string(e['from_label'])}; }}")
	rules.append(f"{root} .message-to::before {{ content: {_css_string(e['to_label'])}; }}")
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
	for kind in ('body', 'chapter', 'section', 'message', 'journal', 'casebook', 'suspects', 'code'):
		s = b.get(kind)
		if not s:
			continue  # (casebook is optional)
		rules.append(
			f".toolbar [data-block=\"{kind}\"] {{ font-family: {_family(s['font'], s.get('alt_fonts', ()))}; "
			f"font-weight: {'bold' if s.get('bold') else 'normal'}; font-style: {'italic' if s.get('italic') else 'normal'}; }}")
	rules.append(f".toolbar [data-mark=\"bold\"], .toolbar [data-mark=\"italic\"] {{ font-family: {_family(b['body']['font'])}; }}")
	rules.append(f".toolbar [data-mark=\"code\"] {{ {inline_code_css} }}")
	return '\n'.join(rules) + '\n'


# What the editor's own stylesheet does for its text area, restated for a bare <body>.
_BOOK_CSS_BASE = """\
/* Written by the book editor from styles.json. Edits here are overwritten. (Sender colors are in each document.) */
html { background: #e9e7e2; }
body {
	box-sizing: content-box; width: %(width)sin; margin: 24px auto; padding: %(margin)sin;
	background: #fff; color: #000; line-height: normal; font-variant-ligatures: none;
	box-shadow: 0 1px 4px rgb(0 0 0 / 18%%);
}
body p, body h1, body h2, body pre, body hr, body figure { margin: 0; padding: 0; }
body p, body h1, body h2, body pre, body figcaption, body .message-from, body .message-to, body .suspect-name { white-space: pre-wrap; overflow-wrap: break-word; }
body hr { border: 0; height: auto; }
body pre code { font: inherit; }
body :not(pre) > code { font-size: inherit; }
body figure img { display: block; margin: 0 auto; height: auto; }
body figcaption:empty { display: none; }
@media print {
	html { background: none; }
	body { width: auto; margin: 0; padding: 0; box-shadow: none; }
}
"""


def sender_rules(senders) -> str:
	"""One rule per sender, coloring that sender's messages: written into each document's own
	<head>, since the colors belong to the document."""
	return ''.join(
		f"body div.message[data-from={_css_string(sender_key(s['name']))}] "
		f"{{ --sender: {s['color']}; --sender-text: {text_color_on(s['color'])}; }}\n"
		for s in senders)


def book_css(styles=None) -> str:
	"""The stylesheet saved next to the documents, for reading them in a browser."""
	styles = styles or load_styles()
	return (
		_BOOK_CSS_BASE % {'width': column_width(styles), 'margin': styles['page']['margin_in']}
		+ to_css(styles, root='body', chrome=False)
		# last, so it wins over the screen rules for the footnotes above
		+ '@media print { body div.footnotes { margin-top: 0; break-before: page; } }\n')
