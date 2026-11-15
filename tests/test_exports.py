"""The exports (RTF, .docx, the print page), and RTF export -> import as a round trip."""
import copy
import hashlib
import io
import re
import unittest
import xml.etree.ElementTree as ET
import zipfile

import bookdoc
from bookdoc.format import _block_runs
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
		self.assertEqual(re.findall(r'\{\\super \[(\d)\]\}', self.rtf), ['1', '2', '3', '4'])
		self.assertIn('\\pagebb', self.rtf)
		self.assertIn('\\tab 2.\\tab A note on code', self.rtf)
		self.assertIn('\\tab 3.\\tab A note of two paragraphs', self.rtf)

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
			for runs in _block_runs(block):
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
				for runs in _block_runs(block):
					kept = []
					for text, marks in runs:
						if 'fnref' in marks:
							continue
						if kept and kept[-1][1] == marks:  # (the text on both sides of a marker is one run again)
							text = kept.pop()[0] + text
						kept.append((text, marks))
					runs[:] = kept
		return blocks

	def assertRoundTrip(self, blocks):
		back, report = self.round_trip(blocks)
		self.assertEqual(self.comparable(back), self.comparable(self.as_exported(blocks)))
		self.assertEqual(report.unknown, [])
		return report

	def test_whole_sample_with_nothing_to_report(self):
		report = self.assertRoundTrip(self.blocks)
		self.assertEqual(report.fixed, [])

	def test_text_boxes_and_pictures(self):
		self.assertRoundTrip(self.without('figures', 'footnotes'))

	def test_footnotes(self):
		# the export labels notes "1." (label in styles.json), set off by tabs
		self.assertRoundTrip(self.without('figures'))

	def test_picture_rows(self):
		# the export writes a row as a table: pictures in one row of cells, captions in the next
		self.assertRoundTrip(self.without('footnotes'))

	def test_row_without_captions(self):
		blocks = self.without('footnotes')
		for block in blocks:
			for figure in block.get('figures', []):
				figure['runs'] = []
		self.assertRoundTrip(blocks)


class RtfImport(unittest.TestCase):
	"""Importing RTF written by hand (or by a word processor), not by the export."""

	def setUp(self):
		rtf_parser_or_skip(self)
		self.folder = make_folder(self)

	def import_rtf(self, body):
		path = self.folder / 'document.rtf'
		path.write_text('{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0\\fnil Source Serif 4;}{\\f1\\fnil Comic Sans MS;}}\n' + body + '}', encoding='ascii')
		return rtfimport.import_rtf(path, styles())

	def test_paragraph_in_no_style_gets_a_note(self):
		blocks, report = self.import_rtf('\\pard\\f1\\fs60 Hello there.\\par')
		self.assertEqual(len(blocks), 1)
		self.assertEqual(blocks[0]['type'], 'body')
		self.assertIn('Comic Sans MS 30pt', blocks[0]['note'])
		self.assertEqual(len(report.unknown), 1)

	def test_chapter_in_either_courier(self):
		# the style is Courier Prime; Courier New is accepted as the same (alt_fonts in styles.json)
		for font in ('Courier Prime', 'Courier New'):
			path = self.folder / 'document.rtf'
			path.write_text('{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0\\fnil ' + font + ';}}\n'
				'\\pard\\qc\\f0\\fs28\\b PART 1: SYZYGY\\b0\\par}', encoding='ascii')
			blocks, report = rtfimport.import_rtf(path, styles())
			self.assertEqual([block['type'] for block in blocks], ['chapter'], font)
			self.assertEqual((report.unknown, report.fixed), ([], []), font)

	def test_journal_in_either_courier(self):
		for font in ('Courier Prime', 'Courier New'):
			path = self.folder / 'document.rtf'
			path.write_text('{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0\\fnil ' + font + ';}}\n'
				'\\pard\\li720\\ri720\\f0\\fs20 Day one.\\par}', encoding='ascii')
			blocks, report = rtfimport.import_rtf(path, styles())
			self.assertEqual([block['type'] for block in blocks], ['journal'], font)
			self.assertEqual((report.unknown, report.fixed), ([], []), font)

	def test_keyword_footnotes(self):
		blocks, report = self.import_rtf(
			'\\pard\\f0\\fs20\\fi720 Text{\\super [Smith]}.\\par\n\\pard\\f0\\fs20 Footnotes\\par\n'
			'\\pard\\f0\\fs20 [smith] First.\\par\n'
			'\\pard\\f0\\fs20 2. A second paragraph that happens to start with a number.\\par\n')
		self.assertEqual(blocks[0]['runs'], [('Text', F()), ('n1', F({'fnref'})), ('.', F())])
		self.assertEqual(blocks[-1], {'type': 'footnotes', 'notes': [{'id': 'n1', 'paras': [
			[('First.', F())], [('2. A second paragraph that happens to start with a number.', F())]]}]})
		self.assertIn('Footnotes are numbered in the order they appear: [Smith] is 1.', [issue.message for issue in report.fixed])

	def test_other_tables_taken_apart(self):
		blocks, report = self.import_rtf(
			'\\trowd\\cellx2000\\cellx4000\n\\pard\\intbl\\f0\\fs20\\fi720 One\\cell\\pard\\intbl\\f0\\fs20\\fi720 Two\\cell\\row\n'
			'\\pard\\f0\\fs20\\fi720 After.\\par\n')
		self.assertEqual([block['runs'] for block in blocks], [[('One', F())], [('Two', F())], [('After.', F())]])
		self.assertTrue(any('table' in issue.message for issue in report.fixed))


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
		for words in ('The Sample Chapter', 'A line', 'Footnotes', 'The second paragraph.', '[4]'):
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
		self.page = bookdoc.printable_html(SAMPLE, self.folder, styles=styles(), title='Sample', print_now=True)

	def test_stands_alone(self):
		self.assertNotIn('<link rel="stylesheet"', self.page)
		self.assertNotIn('src="images/', self.page)
		self.assertEqual(self.page.count('src="data:image/png;base64,'), 4)

	def test_page_setup_and_print_dialog(self):
		self.assertIn('@page { size: 8.5in 11in; margin: 1in; }', self.page)
		self.assertIn('print()', self.page)
		self.assertNotIn('print()', bookdoc.printable_html(SAMPLE, self.folder, title='Sample'))

	def test_prints_what_it_can_of_a_file_it_cant_wholly_read(self):
		page = bookdoc.printable_html('<p>Kept.</p><table><tr><td>A cell</td></tr></table>', self.folder, title='Odd')
		self.assertIn('<p>Kept.</p>', page)

	def test_sender_color_included(self):
		self.assertIn('body div.email[data-from="alice"] { --sender: #b3261e;', self.page)


if __name__ == '__main__':
	unittest.main()
