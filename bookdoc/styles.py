"""The book's look (styles.json) and the email senders (senders.json) of a documents folder."""
import colorsys
import json
import re
from pathlib import Path


STYLES_PATH = Path(__file__).parent.parent / 'styles.json'  # beside the package, at the top of the project


def load_styles():
	return json.loads(STYLES_PATH.read_text(encoding='utf-8'))


# ---------------------------------------------------------------- email senders
#
# The colours of the senders are a table in each document: [{"name": "ALICE", "color": "#b3261e"}, ...]
# (see bookdoc/format.py). An email whose From line is that name (capitals and spacing aside)
# is drawn in that colour. A folder's senders.json is how it used to be done, and is read only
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
	"""White or black, whichever reads better on the given background colour."""
	r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
	return '#000000' if colorsys.rgb_to_yiq(r / 255, g / 255, b / 255)[0] > 0.6 else '#ffffff'


def column_width(styles) -> float:
	"""The width of the text column in inches: the page less its margins."""
	page = styles['page']
	return page['width_in'] - 2 * page['margin_in']
