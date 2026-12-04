"""The book's look (styles.json) and the message senders (senders.json) of a documents folder."""
import colorsys
import json
import re
from pathlib import Path

from .colors import to_hex


STYLES_PATH = Path(__file__).parent.parent / 'styles.json'  # beside the package, at the top of the project


def load_styles():
	"""styles.json, each style that is "like" another filled in from that one. Its colors (color,
	background, default_color, level_colors) may be #rrggbb, #rgb or a CSS name ("fuchsia"), and
	come out #rrggbb; one that is none of those ("default", say) is none: the text's own color, no
	background.
	"""
	styles = json.loads(STYLES_PATH.read_text(encoding='utf-8'))
	blocks = styles['blocks']
	for name, style in blocks.items():
		if style.get('like') in blocks:
			blocks[name] = {**blocks[style['like']], **style}
	for style in blocks.values():
		for key in ('color', 'background', 'default_color'):
			if key in style:
				if color := to_hex(style[key]):
					style[key] = color
				else:
					del style[key]
		if isinstance(style.get('level_colors'), dict):
			style['level_colors'] = {
				level: to_hex(color) for level, color in style['level_colors'].items() if to_hex(color)}
	return styles


def journal_styles(styles) -> list[str]:
	"""The names of the styles a journal entry can take: journal, and those like it."""
	return [name for name, style in styles['blocks'].items() if name == 'journal' or style.get('like') == 'journal']


def journal_style(styles, name=None) -> dict:
	"""A journal entry's style: the one it names (style="casebook"), or journal's own if it names
	none, or one that isn't a journal style in styles.json."""
	return styles['blocks'][name if name in journal_styles(styles) else 'journal']


def star_color(style, level) -> str | None:
	"""The color of a suspect's stars at this level (1 to 5): from the suspect list's style,
	level_colors, as {"5": "#8e44ad"}. None for a level it doesn't name: the text's color."""
	return to_hex((style.get('level_colors') or {}).get(str(level)))


# ---------------------------------------------------------------- message senders
#
# The colors of the senders are a table in each document: [{"name": "ALICE", "color": "#b3261e"}, ...]
# (see bookdoc/format.py). A message whose From line is that name (capitals and spacing aside)
# is drawn in that color. A folder's senders.json is how it used to be done, and is read only
# to give an older document its table the first time it is opened.

SENDERS_FILE = 'senders.json'


COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}$')


def clean_senders(senders) -> list[dict]:
	"""Keep only well-formed entries, so nothing odd reaches the page's CSS or the RTF."""
	cleaned = []
	for sender in senders if isinstance(senders, list) else []:
		if not isinstance(sender, dict):
			continue
		name, color = str(sender.get('name') or '').strip(), str(sender.get('color') or '')
		if name and COLOR_RE.match(color):
			cleaned.append({'name': name, 'color': color.lower()})
	return cleaned


def load_senders(base_dir) -> list[dict]:
	try:
		return clean_senders(json.loads((Path(base_dir) / SENDERS_FILE).read_text(encoding='utf-8')))
	except (OSError, ValueError, TypeError):
		return []


def sender_key(name: str) -> str:
	return ' '.join(name.split()).casefold()


def text_color_on(color: str) -> str:
	"""White or black, whichever reads better on the given background color."""
	r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
	return '#000000' if colorsys.rgb_to_yiq(r / 255, g / 255, b / 255)[0] > 0.6 else '#ffffff'


def column_width(styles) -> float:
	"""The width of the text column in inches: the page less its margins."""
	page = styles['page']
	return page['width_in'] - 2 * page['margin_in']
