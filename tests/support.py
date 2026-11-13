"""What the tests share: the sample document, a documents folder to try it in, and pictures to put there.

sample.html is a document's blocks as the editor saves them, with one of every shape in the
format (see the top of bookdoc/format.py). Its pictures are made here, so the folder needs nothing else.
"""
import json
import shutil
import struct
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).parent
SAMPLE = (HERE / 'sample.html').read_text(encoding='utf-8')
PICTURES = {'wide.png': (300, 150), 'tall.png': (100, 200)}  # file -> (width, height) in pixels
SENDERS = [{'name': 'ALICE', 'color': '#b3261e'}]


def png(width, height) -> bytes:
	"""A real PNG of one colour, of the given size."""
	def chunk(kind, data):
		return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
	rows = (b'\x00' + b'\x80\x40\x20' * width) * height
	return (
		b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
		+ chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def make_folder(test) -> Path:
	"""A documents folder for one test, removed after it: the sample's pictures and senders."""
	folder = Path(tempfile.mkdtemp(prefix='bookeditor-test-'))
	test.addCleanup(shutil.rmtree, folder, ignore_errors=True)
	(folder / 'images').mkdir()
	for name, (width, height) in PICTURES.items():
		(folder / 'images' / name).write_bytes(png(width, height))
	(folder / 'senders.json').write_text(json.dumps(SENDERS), encoding='utf-8')
	return folder


def styles() -> dict:
	"""styles.json, with the measurements the tests check pinned, so editing the book's look
	doesn't break them: US Letter, 1in margins (a 6.5in column), rows 0.25in apart, and
	footnotes marked [1] in the text and numbered 1. in the notes."""
	import bookdoc
	styles = bookdoc.load_styles()
	styles['page'] = {'width_in': 8.5, 'height_in': 11, 'margin_in': 1}
	styles['blocks']['figure'].pop('max_width_in', None)
	styles['blocks']['figure']['row_gap_in'] = 0.25
	styles['blocks']['footnotes'].update(marker='[{n}]', label='{n}.')
	return styles


def rtf_parser_or_skip(test):
	"""The RTF parser the importer uses (a separate project), or skip the test without it."""
	import rtfimport
	try:
		return rtfimport.load_parser()
	except ImportError as error:
		test.skipTest(str(error))
