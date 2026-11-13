"""Pictures in the documents folder: storing them, their sizes, and how a row of them is laid out."""
import re
import struct
from pathlib import Path

from .styles import column_width


# ---------------------------------------------------------------- pictures on disk

IMAGE_EXTENSIONS = {'png': '.png', 'jpeg': '.jpg'}


def store_image(folder, stem: str, data: bytes) -> str:
	"""Save a PNG or JPEG into folder under a name based on stem; returns the file name.

	A name already taken by a different picture gets a number added; the same picture
	again reuses the file that is there.
	"""
	info = image_info(data)
	if not info:
		raise ValueError('only PNG and JPEG pictures can be used')
	stem = re.sub(r'[^\w\- ()]+', '-', stem).strip('- ') or 'picture'
	folder = Path(folder)
	folder.mkdir(parents=True, exist_ok=True)
	number = 1
	while True:
		path = folder / f"{stem}{'' if number == 1 else f'-{number}'}{IMAGE_EXTENSIONS[info[0]]}"
		if not path.exists():
			path.write_bytes(data)
			return path.name
		if path.read_bytes() == data:
			return path.name
		number += 1


def picture_width(pixels: int, chosen_in, styles) -> float:
	"""How wide a picture is, in inches: as chosen in the editor, or else its own size (at
	96 pixels an inch), and never wider than the text column (or the figure style's
	max_width_in, if it sets a smaller one)."""
	limit = min(column_width(styles), styles['blocks']['figure'].get('max_width_in') or column_width(styles))
	return min(chosen_in or pixels / SCREEN_DPI, limit)


def load_picture(base_dir, src):
	"""(bytes, (kind, width, height)) for a picture in the documents folder, or (None, None)."""
	if not (base_dir and src and IMAGE_SRC_RE.match(src)):
		return None, None
	try:
		data = (Path(base_dir) / src).read_bytes()
	except OSError:
		return None, None
	info = image_info(data)
	return (data, info) if info else (None, None)


def picture_ratio(base_dir, src) -> float:
	"""A picture's width over its height (1 if it can't be read)."""
	_, info = load_picture(base_dir, src)
	return info[1] / info[2] if info and info[2] else 1.0


def row_widths(figures, base_dir, styles) -> list:
	"""The width of each picture in a row, in inches; the same rule the editor lays a row out by.

	If every picture has its own width (set in the editor), those, unless together with the gaps
	between them they would overflow the text column: then all are scaled down in proportion.
	Otherwise the pictures are all made one height and fill the column, so each one's share is
	in proportion to its width over its height.
	"""
	gap = styles['blocks']['figure'].get('row_gap_in', 0.25) * (len(figures) - 1)
	column = column_width(styles)
	chosen = [figure.get('width_in') for figure in figures]
	if all(chosen):
		room = column - gap
		return chosen if sum(chosen) <= room else [width * room / sum(chosen) for width in chosen]
	ratios = [picture_ratio(base_dir, figure.get('src')) for figure in figures]
	return [(column - gap) * ratio / sum(ratios) for ratio in ratios]


IMAGE_SRC_RE = re.compile(r'^images/[\w\- .()]+\.(png|jpe?g)$', re.IGNORECASE)


SCREEN_DPI = 96  # a picture's natural size on screen: 96 pixels to the inch


def image_info(data: bytes):
	"""(kind, width, height) in pixels for a PNG or JPEG, or None for anything else."""
	if data[:8] == b'\x89PNG\r\n\x1a\n' and len(data) >= 24:
		return ('png', *struct.unpack('>II', data[16:24]))
	if data[:2] == b'\xff\xd8':
		i = 2
		while i + 9 < len(data) and data[i] == 0xFF:
			marker = data[i + 1]
			if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):  # a start-of-frame segment
				height, width = struct.unpack('>HH', data[i + 5:i + 9])
				return ('jpeg', width, height)
			i += 2 + struct.unpack('>H', data[i + 2:i + 4])[0]
	return None
