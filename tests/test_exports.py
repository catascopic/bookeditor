"""The exports (RTF, .docx, the print page, Markdown), and RTF export -> import as a round trip."""
import copy
import hashlib
import html as htmllib
import io
import re
import unittest
import xml.etree.ElementTree as ET
import zipfile

import bookdoc
from bookdoc.format import _block_runs
import rtfimport
from tests.support import PICTURES, SAMPLE, SAMPLE_MD, make_folder, rtf_parser_or_skip, styles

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
		self.assertEqual(re.findall(r'\{\\super \[(\d)\]\}', self.rtf), ['1', '2', '3', '4', '5'])
		self.assertIn('\\pagebb', self.rtf)
		self.assertIn('\\tab 2.\\tab A note on code', self.rtf)
		self.assertIn('\\tab 3.\\tab A note of two paragraphs', self.rtf)

	def test_import_notes_left_out(self):
		self.assertNotIn('Closest style', self.rtf)

	def test_casebook_headed_and_shaded_darker_than_a_journal(self):
		colors = re.search(r'\{\\colortbl ;(.*?)\}', self.rtf).group(1).split(';')
		shade = colors.index('\\red227\\green210\\blue171') + 1  # (color 0 is the default, before the first ;)
		# a header, the subheader straight under it, and a subheader between paragraphs, spaced as they are
		self.assertIn(f'\\cbpat{shade}\\sl240\\slmult1\\qc\\plain\\f0\\fs20\\b 1. The {{\\i Jimmy Buffett}} Incident\\par', self.rtf)
		self.assertIn('\\sa200\\brdrt', re.search(r'[^\n]*Fall 2004[^\n]*', self.rtf).group())
		self.assertIn('\\qc\\plain\\f0\\fs20\\i Fall 2004, Ms. Turner\\u8217?s Science class\\par', self.rtf)
		self.assertIn('\\qc\\plain\\f0\\fs20\\i Later that week\\par', self.rtf)
		self.assertIn('\\red243\\green233\\blue210', colors)  # the journal's

	def test_suspects_named_with_their_stars(self):
		fonts = re.findall(r'\{\\f(\d+)\\fnil\\fcharset0 ([^;]*);\}', self.rtf)
		symbols = dict((name, number) for number, name in fonts)['Segoe UI Symbol']
		star = '\\u9733?'
		self.assertIn(f'\\b Edwin Albright {{\\f{symbols} {star * 4}}}\\par', self.rtf)
		self.assertIn(f'\\b Sarah & \\u8220?Co.\\u8221? {{\\f{symbols} {star * 3}}}\\par', self.rtf)


class RtfRoundTrip(unittest.TestCase):
	"""Export a document as RTF, import it again, and get the same blocks back.

	What RTF can't say comes back as what it looks like: a picture without a width of its own
	comes back at the width it was drawn, and footnote IDs are numbered afresh (n1, n2...).
	The importer is for one collection of files, made before suspect lists, casebook entries and
	headers in journal entries: those are left out of the sample here.
	"""

	def setUp(self):
		rtf_parser_or_skip(self)
		self.folder = make_folder(self)
		self.styles = styles()
		plain = lambda block: block['type'] != 'journal' or (
			not block['style'] and all(inner['type'] == 'body' for inner in block['blocks']))
		self.blocks = [block for block in bookdoc.parse_html(SAMPLE) if block['type'] != 'suspects' and plain(block)]
		self.blocks[-1]['notes'] = [note for note in self.blocks[-1]['notes'] if note['id'] != 'cb1']  # (the casebook's)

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

	def test_casebook_shaded_and_suspects_starred(self):
		fills = [shading.get(f'{W}fill') for shading in self.document.iter(f'{W}shd')]
		self.assertIn('E3D2AB', fills)  # the casebook's
		self.assertIn('F3E9D2', fills)  # the journal's
		stars = [run for run in self.document.iter(f'{W}r') if ''.join(t.text or '' for t in run.iter(f'{W}t')).strip() == '★★★★']
		self.assertEqual(len(stars), 1)
		self.assertEqual(next(stars[0].iter(f'{W}rFonts')).get(f'{W}ascii'), 'Segoe UI Symbol')

	def test_suspects_on_a_background_if_they_have_one(self):
		shaded = styles()
		shaded['blocks']['suspects']['background'] = '#d9e7f5'
		self.assertIn('background: #d9e7f5;', next(line for line in bookdoc.to_css(shaded).splitlines() if 'div.suspects {' in line))
		self.assertNotIn('background', next(line for line in bookdoc.to_css(styles()).splitlines() if 'div.suspects {' in line))
		suspects = '<div class="suspects"><div class="suspect" data-level="2"><div class="suspect-name">Edwin</div><p>Strong.</p></div></div>'
		with zipfile.ZipFile(io.BytesIO(bookdoc.html_to_docx(suspects, styles=shaded))) as docx:
			document = ET.fromstring(docx.read('word/document.xml'))
		fills = [shading.get(f'{W}fill') for shading in document.iter(f'{W}shd')]
		self.assertEqual(fills.count('D9E7F5'), 2)  # the name and the paragraph

	def test_stars_in_their_levels_color(self):
		colored = styles()
		colored['blocks']['suspects']['level_colors'] = {'4': '#8e44ad', '5': 'default'}
		suspects = '<div class="suspects"><div class="suspect" data-level="4"><div class="suspect-name">Edwin</div><p>Strong.</p></div></div>'
		with zipfile.ZipFile(io.BytesIO(bookdoc.html_to_docx(suspects, styles=colored))) as docx:
			document = ET.fromstring(docx.read('word/document.xml'))
		stars = [run for run in document.iter(f'{W}r') if ''.join(t.text or '' for t in run.iter(f'{W}t')) == '★★★★']
		self.assertEqual(next(stars[0].iter(f'{W}color')).get(f'{W}val'), '8E44AD')
		rtf = bookdoc.html_to_rtf(suspects, styles=colored)
		self.assertIn('\\red142\\green68\\blue173;', rtf)
		self.assertIn('{\\f0\\cf1 ' + '\\u9733?' * 4 + '}', rtf)
		self.assertIn('body div.suspect[data-level="4"] > .suspect-name::after { content: " ★★★★"; font-family: "Segoe UI Symbol", serif; color: #8e44ad; }',
			bookdoc.book_css(colored))
		editor = bookdoc.to_css(colored)
		self.assertIn('.ProseMirror div.suspect[data-level="4"] { --star-color: #8e44ad; }', editor)
		self.assertIn('.ProseMirror .suspect-stars { --star-color-4: #8e44ad; }', editor)  # (for the preview on hover)
		self.assertNotIn('data-level="5"] { --star-color', editor)  # (not a color: the text's own)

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
		self.blocks, self.senders = bookdoc.parse_document(SAMPLE)
		self.page = bookdoc.printable_html(
			self.blocks, self.folder, styles=styles(), title='Sample', print_now=True, senders=self.senders)

	def test_stands_alone(self):
		self.assertNotIn('<link rel="stylesheet"', self.page)
		self.assertNotIn('src="images/', self.page)
		self.assertEqual(self.page.count('src="data:image/png;base64,'), 4)

	def test_page_setup_and_print_dialog(self):
		self.assertIn('@page { size: 8.5in 11in; margin: 1in; }', self.page)
		self.assertIn('print()', self.page)
		self.assertNotIn('print()', bookdoc.printable_html(self.blocks, self.folder, title='Sample'))

	def test_sender_color_included(self):
		self.assertIn('body div.message[data-from="alice"] { --sender: #b3261e;', self.page)

	def test_suspects_stars_drawn_by_the_css(self):
		self.assertIn('<div class="suspect" data-level="4">', self.page)
		css = bookdoc.book_css()
		for level in range(1, 6):
			stars = '★' * level
			self.assertIn(f'body div.suspect[data-level="{level}"] > .suspect-name::after {{ content: " {stars}";', css)
		self.assertNotIn('suspect-name::after', bookdoc.to_css())  # (the editor draws its own, to be clicked)



class Markdown(unittest.TestCase):
	def md(self, *blocks):
		return bookdoc.to_markdown(list(blocks))

	@staticmethod
	def para(*runs):
		return {'type': 'body', 'runs': list(runs)}

	def rendered(self, markdown):
		"""The Markdown as HTML, as CommonMark has it (markdown-it), to check it shows as meant. (Plain
		CommonMark has no footnotes: they show as written.)"""
		try:
			from markdown_it import MarkdownIt
		except ImportError:
			self.skipTest('markdown-it-py is not installed')
		return MarkdownIt('commonmark').render(markdown)

	def test_the_sample(self):
		self.assertEqual(bookdoc.to_markdown(bookdoc.parse_html(SAMPLE)), SAMPLE_MD)

	def test_the_sample_shows_as_meant(self):
		html = self.rendered(SAMPLE_MD)
		for shown in (
				'<h1>The Sample Chapter</h1>', '<h2>A section with <em>upright</em> words</h2>',
				'<strong>bold</strong>, <em>italic</em>, <em><strong>both</strong></em> and <code>inline code</code>',
				'<p>A line<br />\nbroken in two.</p>', '<hr />', '<p><img src="images/wide.png" alt="" /><br />\nLeft</p>',
				'<blockquote>\n<p><strong>From:</strong> ALICE<br />\n<strong>To:</strong> BOB</p>\n<p>Bob, see the note.[^4]</p>',
				'<blockquote>\n<p><strong>1. The <em>Jimmy Buffett</em> Incident</strong><br />\n<em>Fall 2004, Ms. Turner’s Science class</em></p>',
				'<li>\n<p><strong>Edwin Albright</strong> ★★★★</p>\n<p>Strong, empirical evidence.</p>\n</li>',
				'<p>Probably knows the <em>truth</em>.</p>\n</li>\n</ul>'):
			self.assertIn(shown, html)
		self.assertIn('print(&quot;a \\\\ b &amp; {c}&quot;)\n}\n</code></pre>', html)  # (as written, backslashes and all)

	def test_text_that_looks_like_markdown_stays_text(self):
		for text in (
				'# not a header', '###### nor this', '> not a quotation', '- not a list', '+ nor this', '* nor this',
				'1. nor this', '12) nor this', '*not italic*', '**not bold**', '_nor this_', '`not code`',
				'[not](a link)', '![not](a picture)', '<b>not a tag</b>', 'a back\\slash', 'a trailing back\\',
				'---', '===', '- - -', '    four spaces first'):
			with self.subTest(text=text):
				self.assertEqual(self.rendered(self.md(self.para((text, F())))), f'<p>{htmllib.escape(text.strip(), quote=False)}</p>\n')

	def test_marks_and_the_spaces_at_their_edges(self):
		markdown = self.md(self.para(
			('Some', F()), (' bold ', F('b')), ('and both', F('bi')), (' then ', F('i')), ('plain, ', F()),
			('code `with` ticks', F({'code'})), ('.', F())))
		self.assertEqual(markdown, 'Some **bold *and both*** *then* plain, ``code `with` ticks``.\n')
		self.assertEqual(self.rendered(markdown), (
			'<p>Some <strong>bold <em>and both</em></strong> <em>then</em> plain, <code>code `with` ticks</code>.</p>\n'))

	def test_a_line_broken_in_a_box_and_lines_of_a_header(self):
		message = {'type': 'message', 'from': [('ALICE', F())], 'to': [], 'paras': [[('One\nTwo', F())], []]}
		markdown = self.md({'type': 'section', 'runs': [('A\nsection #', F())]}, message)
		self.assertEqual(markdown, '## A section \\#\n\n> **From:** ALICE\n>\n> One\\\n> Two\n')
		self.assertEqual(self.rendered(markdown), (
			'<h2>A section #</h2>\n<blockquote>\n<p><strong>From:</strong> ALICE</p>\n<p>One<br />\nTwo</p>\n</blockquote>\n'))

	def test_a_code_block_holding_backticks(self):
		code = 'Fenced:\n```\nnot the end\n```'
		markdown = self.md({'type': 'code', 'runs': [(code, F())]})
		self.assertTrue(markdown.startswith('````\n'))
		self.assertEqual(self.rendered(markdown), f'<pre><code>{code}\n</code></pre>\n')

	def test_footnotes_numbered_by_their_markers(self):
		notes = {'type': 'footnotes', 'notes': [
			{'id': 'gone', 'paras': [[('Its marker was deleted.', F())]]},
			{'id': 'b', 'paras': [[('First.', F())], [('Second, ', F()), ('italic', F('i'))]]}]}
		markdown = self.md(self.para(('Text.', F()), ('b', F({'fnref'}))), notes)
		self.assertEqual(markdown, (
			'Text.[^1]\n\n[^1]: First.\n\n    Second, *italic*\n\n[^2]: Its marker was deleted.\n'))

	def test_a_journals_headers_anywhere(self):
		line = lambda kind, text: {'type': kind, 'runs': [(text, F())]}
		journal = {'type': 'journal', 'style': None, 'blocks': [
			line('section', 'Monday'), line('body', 'Rain.'), line('chapter', 'Later'), line('section', 'Tuesday'),
			line('chapter', 'Last')]}
		markdown = self.md(journal)
		self.assertEqual(markdown, '> *Monday*\n>\n> Rain.\n>\n> **Later**\\\n> *Tuesday*\n>\n> **Last**\n')
		self.assertEqual(self.rendered(markdown), (
			'<blockquote>\n<p><em>Monday</em></p>\n<p>Rain.</p>\n<p><strong>Later</strong><br />\n<em>Tuesday</em></p>\n'
			'<p><strong>Last</strong></p>\n</blockquote>\n'))
		self.assertEqual(self.md({'type': 'journal', 'style': 'casebook', 'blocks': [line('body', 'Rain.')]}), '> Rain.\n')

	def test_what_markdown_cant_show_is_left_out(self):
		markdown = self.md(
			self.para(), {'type': 'chapter', 'runs': []}, {'type': 'journal', 'style': None, 'blocks': [{'type': 'body', 'runs': []}]},
			{'type': 'figure', 'src': 'images/my picture (2).png', 'runs': [], 'width_in': 3.0},
			{'type': 'body', 'runs': [('Noted.', F())], 'note': 'Was Arial.'})
		self.assertEqual(markdown, '![](<images/my picture (2).png>)\n\nNoted.\n')
		self.assertIn('src="images/my%20picture%20(2).png"', self.rendered(markdown))


if __name__ == '__main__':
	unittest.main()
