"""The exports (RTF, .docx, the print page), and RTF export -> import as a round trip."""
import copy
import hashlib
import io
import re
import unittest
import xml.etree.ElementTree as ET
import zipfile

import bookdoc
import rtfimport
from tests.support import PICTURES, SAMPLE, make_folder, rtf_parser_or_skip, styles

F = frozenset
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


class Rtf(unittest.TestCase):
	def setUp(self):
		self.folder = make_folder(self)
		self.rtf = bookdoc.html_to_rtf(SAMPLE, styles=styles(), base_dir=self.folder)

	def test_one_balanced_group(self):
		self.assertTrue(self.rtf.startswith('{\\rtf1\\ansi'))
		depth = 0
		for brace in re.sub(r'\\[\\{}]', '', self.rtf):
			depth += {'{': 1, '}': -1}.get(brace, 0)
			self.assertGreaterEqual(depth, 0)
		self.assertEqual(depth, 0)
		self.assertTrue(self.rtf.rstrip().endswith('}'))

	def test_ascii_only(self):
		self.rtf.encode('ascii')  # everything else is escaped

	def test_page_size_and_margins(self):
		self.assertIn('\\paperw12240\\paperh15840\\margl1440\\margr1440\\margt1440\\margb1440', self.rtf)

	def test_pictures_embedded_at_their_widths(self):
		self.assertEqual(self.rtf.count('\\pngblip'), 4)  # two alone, two in the row
		self.assertIn('\\picwgoal4320', self.rtf)  # the 3in picture
		self.assertIn('\\picwgoal1500', self.rtf)  # 100px at 96 to the inch

	def test_missing_picture_said_so(self):
		rtf = bookdoc.html_to_rtf('<figure><img src="images/gone.png"><figcaption></figcaption></figure>', base_dir=self.folder)
		self.assertIn('[missing picture: images/gone.png]', rtf)

	def test_footnotes_numbered_in_order_on_a_page_of_their_own(self):
		self.assertEqual(re.findall(r'\{\\super \[(\d)\]\}', self.rtf), ['1', '2', '3'])
		self.assertIn('\\pagebb', self.rtf)
		self.assertIn('\\tab 2.\\tab A note of two paragraphs', self.rtf)

	def test_import_notes_left_out(self):
		self.assertNotIn('Closest style', self.rtf)


class RtfRoundTrip(unittest.TestCase):
	"""Export a document as RTF, import it again, and get the same blocks back.

	What RTF can't say comes back as what it looks like: a picture without a width of its own
	comes back at the width it was drawn, and footnote IDs are numbered afresh (n1, n2...).
	"""

	def setUp(self):
		rtf_parser_or_skip(self)
		self.folder = make_folder(self)
		self.styles = styles()
		self.blocks = bookdoc.parse_html(SAMPLE)

	def round_trip(self, blocks):
		path = self.folder / 'trip.rtf'
		path.write_text(bookdoc.to_rtf(blocks, self.styles, self.folder), encoding='ascii')
		store = lambda data, kind: 'images/' + bookdoc.store_image(self.folder / 'images', 'imported', data)
		return rtfimport.import_rtf(path, self.styles, store_picture=store)

	def as_exported(self, blocks):
		"""blocks as they should come back: see above. Import notes aren't exported."""
		blocks = copy.deepcopy(blocks)
		for block in blocks:
			block.pop('note', None)
			if block['type'] == 'figure':
				pixels = PICTURES[block['src'].split('/')[-1]][0]
				block['width_in'] = round(bookdoc.picture_width(pixels, block['width_in'], self.styles), 2)
			elif block['type'] == 'figures':
				widths = bookdoc.row_widths(block['figures'], self.folder, self.styles)
				for figure, width in zip(block['figures'], widths):
					figure['width_in'] = round(width, 2)
		return blocks

	def comparable(self, blocks):
		"""blocks with each picture known by its content, and footnote IDs numbered in order."""
		blocks, ids = copy.deepcopy(blocks), {}
		figures = [block for block in blocks if block['type'] == 'figure']
		figures += [figure for block in blocks if block['type'] == 'figures' for figure in block['figures']]
		for figure in figures:
			figure['src'] = hashlib.sha1((self.folder / figure['src']).read_bytes()).hexdigest()[:10]
		for block in blocks:
			for runs in bookdoc._block_runs(block):
				runs[:] = [(ids.setdefault(text, f'n{len(ids) + 1}'), marks) if 'fnref' in marks else (text, marks)
					for text, marks in runs]
			for note in block.get('notes', []):
				note['id'] = ids.get(note['id'], note['id'])
		return blocks

	def without(self, *kinds):
		"""The sample without the given block types; without footnotes, without their markers too."""
		blocks = [block for block in copy.deepcopy(self.blocks) if block['type'] not in kinds]
		if 'footnotes' in kinds:
			for block in blocks:
				for runs in bookdoc._block_runs(block):
					runs[:] = [run for run in runs if 'fnref' not in run[1]]
		return blocks

	def assertRoundTrip(self, blocks):
		back, report = self.round_trip(blocks)
		self.assertEqual(self.comparable(back), self.comparable(self.as_exported(blocks)))
		self.assertEqual(report.unknown, [])
		return report

	def test_text_boxes_and_pictures(self):
		report = self.assertRoundTrip(self.without('figures', 'footnotes'))
		self.assertEqual(report.fixed, [])

	@unittest.expectedFailure
	def test_footnotes(self):
		# Known bug: the export labels each note "1.", "2." (label in styles.json), but the
		# importer only takes a note that starts with a [keyword], so the notes come back as
		# body text after empty footnotes.
		self.assertRoundTrip(self.without('figures'))

	@unittest.expectedFailure
	def test_picture_rows(self):
		# Known bug: the export writes a row as a table, and the RTF parser doesn't know table
		# cells, so the row's pictures, its captions and the paragraph after it come back as
		# one paragraph.
		self.assertRoundTrip(self.without('footnotes'))

	def test_paragraph_in_no_style_gets_a_note(self):
		path = self.folder / 'odd.rtf'
		path.write_text('{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0\\fnil Comic Sans MS;}}\\pard\\f0\\fs60 Hello there.\\par}', encoding='ascii')
		blocks, report = rtfimport.import_rtf(path, self.styles)
		self.assertEqual(len(blocks), 1)
		self.assertEqual(blocks[0]['type'], 'body')
		self.assertIn('Comic Sans MS 30pt', blocks[0]['note'])
		self.assertEqual(len(report.unknown), 1)


class Docx(unittest.TestCase):
	def setUp(self):
		self.folder = make_folder(self)
		data = bookdoc.html_to_docx(SAMPLE, styles=styles(), base_dir=self.folder)
		self.docx = zipfile.ZipFile(io.BytesIO(data))
		self.addCleanup(self.docx.close)
		self.document = ET.fromstring(self.docx.read('word/document.xml'))

	def test_every_part_is_well_formed(self):
		self.assertIsNone(self.docx.testzip())
		for name in self.docx.namelist():
			if name.endswith(('.xml', '.rels')):
				ET.fromstring(self.docx.read(name))

	def test_pictures_embedded_and_linked(self):
		embeds = [blip.get(f'{R}embed') for blip in self.document.iter('{http://schemas.openxmlformats.org/drawingml/2006/main}blip')]
		self.assertEqual(len(embeds), 4)
		relations = ET.fromstring(self.docx.read('word/_rels/document.xml.rels'))
		targets = {relation.get('Id'): relation.get('Target') for relation in relations}
		for embed in embeds:
			self.assertIn(f'word/{targets[embed]}', self.docx.namelist())

	def test_text_and_footnotes(self):
		text = ''.join(t.text or '' for t in self.document.iter(f'{W}t'))
		for words in ('The Sample Chapter', 'A line', 'Footnotes', 'The second paragraph.', '[3]'):
			self.assertIn(words, text)
		self.assertNotIn('Closest style', text)

	def test_t_junction_hyphen_does_not_break(self):
		self.assertGreaterEqual(len(list(self.document.iter(f'{W}noBreakHyphen'))), 2)  # T-junction, X-ray

	def test_page_size(self):
		size = next(self.document.iter(f'{W}pgSz'))
		self.assertEqual((size.get(f'{W}w'), size.get(f'{W}h')), ('12240', '15840'))

	def test_ends_with_a_paragraph_even_after_a_row(self):
		# Word won't open a document whose body ends in a table
		row = '<div class="figure-row"><figure><img src="images/wide.png"><figcaption></figcaption></figure><figure><img src="images/tall.png"><figcaption></figcaption></figure></div>'
		with zipfile.ZipFile(io.BytesIO(bookdoc.html_to_docx(row, base_dir=self.folder))) as docx:
			body = next(ET.fromstring(docx.read('word/document.xml')).iter(f'{W}body'))
		self.assertEqual([child.tag for child in body][-2:], [f'{W}p', f'{W}sectPr'])


class PrintPage(unittest.TestCase):
	def setUp(self):
		self.folder = make_folder(self)
		self.page = bookdoc.printable_html(SAMPLE, self.folder, styles=styles(), fallback_title='Sample', print_now=True)

	def test_stands_alone(self):
		self.assertNotIn('<link rel="stylesheet"', self.page)
		self.assertNotIn('src="images/', self.page)
		self.assertEqual(self.page.count('src="data:image/png;base64,'), 4)

	def test_page_setup_and_print_dialog(self):
		self.assertIn('@page { size: 8.5in 11in; margin: 1in; }', self.page)
		self.assertIn('print()', self.page)
		self.assertNotIn('print()', bookdoc.printable_html(SAMPLE, self.folder, fallback_title='Sample'))

	def test_sender_colour_included(self):
		self.assertIn('body div.email[data-from="alice"] { --sender: #b3261e;', self.page)


if __name__ == '__main__':
	unittest.main()
