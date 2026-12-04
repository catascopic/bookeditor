"""The document format: reading it, writing it, and saving it as a complete file."""
import re
import unittest

import bookdoc
from bookdoc.rtf import _escape, _escape_text
from tests.support import SAMPLE, SAMPLE_XML, make_folder, styles

F = frozenset
FOOTNOTE_IDS = ['k3x', 'c5', 'q7', 'zz9', 'cb1']
BLOCKS = SAMPLE.split('\n', 1)[1]  # the sample without its sender table: what blocks_to_html writes
SENDERS = [{'name': 'ALICE', 'color': '#b3261e'}]  # the sample's table


class ReadAndWrite(unittest.TestCase):
	def test_writer_gives_back_the_file_it_read(self):
		self.assertEqual(bookdoc.blocks_to_html(bookdoc.parse_html(SAMPLE)), BLOCKS)

	def test_sender_table_is_read_apart_from_the_blocks(self):
		blocks, senders = bookdoc.parse_document(SAMPLE, strict=True)
		self.assertEqual(senders, [{'name': 'ALICE', 'color': '#b3261e'}])
		self.assertEqual(blocks, bookdoc.parse_html(BLOCKS))
		self.assertIsNone(bookdoc.parse_document(BLOCKS)[1])  # no table, as in a file from before tables
		self.assertEqual(bookdoc.parse_document('<script type="application/json" id="senders">{oops</script>')[1], [])
		self.assertEqual(bookdoc.senders_script(senders) + BLOCKS, SAMPLE)

	def test_every_shape_is_read(self):
		blocks = bookdoc.parse_html(SAMPLE)
		self.assertEqual([block['type'] for block in blocks], [
			'chapter', 'section', 'body', 'body', 'body', 'body', 'dinkus', 'code', 'figure', 'figure',
			'figures', 'journal', 'message', 'journal', 'suspects', 'body', 'footnotes'])
		_, section, marks, _, broken, noted, _, code, wide, tall, row, journal, message, casebook, suspects, _, notes = blocks
		self.assertEqual(section['runs'], [('A section with ', F()), ('upright', F('i')), (' words', F())])
		self.assertEqual(marks['runs'], [
			('Plain text, ', F()), ('bold', F('b')), (', ', F()), ('italic', F('i')), (', ', F()),
			('both', F('bi')), (' and ', F()), ('inline code', F({'code'})), ('.', F()), ('k3x', F({'fnref'}))])
		self.assertEqual(broken['runs'], [('A line\nbroken in two.', F())])
		self.assertEqual(noted['note'], 'Was Arial 11pt, left. Closest style: Body.')
		self.assertEqual(code['runs'], [
			('for (i = 0; i < 10; i++) {\n\tprint("a \\\\ b & {c}")', F()), ('c5', F({'fnref'})), ('\n}', F())])
		self.assertEqual((wide['src'], wide['width_in']), ('images/wide.png', 3.0))
		self.assertEqual((tall['src'], tall['width_in'], tall['runs']), ('images/tall.png', None, []))
		self.assertEqual([figure['runs'] for figure in row['figures']], [[('Left', F())], [('Right', F())]])
		self.assertEqual((journal['style'], [inner['type'] for inner in journal['blocks']]), (None, ['body', 'body']))
		self.assertEqual((casebook['style'], [inner['type'] for inner in casebook['blocks']]), (
			'casebook', ['chapter', 'section', 'body', 'section', 'body']))
		header, subheader, _, later, theory = casebook['blocks']
		self.assertEqual(header['runs'], [('1. The ', F()), ('Jimmy Buffett', F('i')), (' Incident', F())])
		self.assertEqual(subheader['runs'], [('Fall 2004, Ms. Turner’s Science class', F())])
		self.assertEqual((later['runs'], theory['runs']), ([('Later that week', F())], [('Theory:', F('b')), (' He knew.', F())]))
		self.assertEqual([(s['name'], s['level'], len(s['paras'])) for s in suspects['suspects']], [
			([('Edwin Albright', F())], 4, 1), ([('Sarah & “Co.”', F())], 3, 2)])
		self.assertEqual((message['from'], message['to'], len(message['paras'])), ([('ALICE', F())], [('BOB', F())], 2))
		self.assertEqual([note['id'] for note in notes['notes']], FOOTNOTE_IDS)
		self.assertEqual([len(note['paras']) for note in notes['notes']], [1, 1, 2, 1, 1])

	def test_footnotes_are_numbered_by_their_markers(self):
		blocks = bookdoc.parse_html(SAMPLE)
		self.assertEqual(bookdoc.footnote_numbers(blocks), {'k3x': 1, 'c5': 2, 'q7': 3, 'zz9': 4, 'cb1': 5})
		# the numbers in a file are only for reading it: wrong ones are put right on writing
		muddled = SAMPLE.replace('">1</a>', '">7</a>').replace('">3</a>', '">1</a>')
		self.assertEqual(bookdoc.blocks_to_html(bookdoc.parse_html(muddled)), BLOCKS)

	def test_a_suspects_level_is_one_to_five(self):
		for given, read in (('4', 4), (' 5 ', 5), ('0', 1), ('6', 1), ('four', 1), (None, 1)):
			level = '' if given is None else f' data-level="{given}"'
			html = f'<div class="suspects"><div class="suspect"{level}><div class="suspect-name">A</div><p></p></div></div>'
			with self.subTest(given=given):
				self.assertEqual(bookdoc.parse_html(html)[0]['suspects'][0]['level'], read)

	def test_shapes_sent_before_are_read_the_new_way(self):
		# (from an editor page opened before they changed, and a document.html from then)
		old = (
			'<div class="email"><div class="email-from">ALICE</div><div class="email-to">BOB</div><p>Hi.</p></div>'
			'<div class="casebook"><div class="box-title">Case</div><div class="box-subtitle"></div><p>x</p></div>'
			'<div class="journal"><div class="box-title"></div><div class="box-subtitle">Monday</div><p>y</p></div>')
		self.assertEqual(bookdoc.blocks_to_html(bookdoc.parse_html(old, strict=True)), (
			'<div class="message" data-from="alice">\n<div class="message-from">ALICE</div>\n<div class="message-to">BOB</div>\n<p>Hi.</p>\n</div>\n'
			'<div class="journal" data-style="casebook">\n<h1>Case</h1>\n<p>x</p>\n</div>\n'
			'<div class="journal">\n<h2>Monday</h2>\n<p>y</p>\n</div>\n'))

	def test_a_journal_style_is_a_name(self):
		html = lambda style: f'<div class="journal" data-style="{style}"><p>x</p></div>'
		self.assertEqual(bookdoc.parse_html(html('casebook'))[0]['style'], 'casebook')
		self.assertEqual(bookdoc.parse_html(html('journal'))[0]['style'], None)  # (its own)
		with self.assertRaises(bookdoc.UnknownContent) as refused:
			bookdoc.parse_html(html('Case Book'), strict=True)
		self.assertIn('data-style="Case Book"', str(refused.exception))


class SavedFile(unittest.TestCase):
	"""What the server saves when the editor sends its blocks: the XML of them (see app.write_document)."""

	def setUp(self):
		self.saved = self.save(SAMPLE)

	def save(self, blocks_html):
		return bookdoc.document_xml(bookdoc.parse_document(blocks_html, strict=True)[0])

	def test_the_sample_is_saved_as_sample_xml(self):
		self.assertEqual(self.saved, SAMPLE_XML)

	def test_blocks_survive_saving(self):
		self.assertEqual(bookdoc.parse_xml(self.saved, strict=True), bookdoc.parse_html(SAMPLE))
		self.assertEqual(bookdoc.read_document(self.saved), bookdoc.parse_html(SAMPLE))

	def test_what_the_editor_sends_is_written_the_files_way(self):
		sent = (
			'<p><em><strong>both</strong></em>&nbsp;and <b>bold</b></p>'
			'<div class="message"><div class="message-from">Bob  Smith</div><div class="message-to"></div><p></p></div>'
			'<div class="journal" data-style="casebook"><h2>Monday</h2><p>x</p><h1>Later</h1></div>')
		self.assertEqual(bookdoc.blocks_to_xml(bookdoc.parse_html(sent)), (
			'<p><b><i>both</i></b>&#160;and <b>bold</b></p>\n'
			'<message from="Bob  Smith" to="">\n\t<p></p>\n</message>\n'
			'<journal style="casebook">\n\t<subheading>Monday</subheading>\n\t<p>x</p>\n\t<heading>Later</heading>\n</journal>\n'))

	def test_what_the_format_cant_hold_is_refused_not_lost(self):
		for sent, named in (
				('<p>Kept.</p><table><tr><td>A cell</td></tr></table>', '<table>'),
				('<p>Kept.</p><div>Loose text</div>', '“Loose text”'),
				('<p>Kept.</p><img src="images/wide.png">', '<img>'),
				('<p>Kept <u>underlined</u>.</p>', '<u>'),
				('<p>Kept <a href="https://example.com">a link</a>.</p>', '<a>'),
				('<p>E = mc<sup>2</sup></p>', '<sup>')):
			with self.subTest(sent=sent), self.assertRaises(bookdoc.UnknownContent) as refused:
				self.save(sent)
			self.assertIn(named, str(refused.exception))
		# the same is only passed over where nothing is saved: exports, and the print page
		self.assertEqual(bookdoc.parse_html('<p>Kept.</p><table><tr><td>A cell</td></tr></table>'), [
			{'type': 'body', 'runs': [('Kept.', F())]}])

	def test_saving_again_changes_nothing(self):
		self.assertEqual(self.save(bookdoc.editor_text(bookdoc.parse_xml(self.saved), SENDERS)), self.saved)

	def test_line_breaks_in_what_the_editor_sends_dont_matter(self):
		# the editor sends its blocks all on one line; the file has one block a line either way
		self.assertEqual(self.save(re.sub(r'>\n(?=<)', '>', SAMPLE)), self.saved)

	def test_a_file_of_its_own_with_no_colors_in_it(self):
		self.assertTrue(self.saved.startswith('<?xml version="1.0" encoding="utf-8"?>\n<document format="5">\n'))
		self.assertTrue(self.saved.endswith('</footnotes>\n</document>\n'))
		self.assertNotIn('#b3261e', self.saved)  # its colors are in senders.txt beside it

	def test_empty_document_is_one_empty_paragraph(self):
		self.assertEqual(self.save(''), '<?xml version="1.0" encoding="utf-8"?>\n<document format="5">\n<p></p>\n</document>\n')


class XmlFile(unittest.TestCase):
	"""Reading the saved XML: strictly, since it may be edited by hand."""

	def doc(self, body):
		return f'<?xml version="1.0" encoding="utf-8"?>\n<document format="5">\n{body}</document>\n'

	def refused(self, body):
		with self.assertRaises(bookdoc.UnknownContent) as refused:
			bookdoc.parse_xml(self.doc(body), strict=True)
		return str(refused.exception)

	def test_what_the_format_cant_hold_is_named_with_its_line(self):
		for body, named in (
				('<p>One.</p>\n<gizmo>\n\t<p>x</p>\n</gizmo>\n', '<gizmo> (line 4)'),
				('<suspectlist>\n\t<suspect name="Edwin" level="6"><p>x</p></suspect>\n</suspectlist>\n',
				 'level="6" (a level is a whole number, 1 to 5) (line 4)'),
				('<suspectlist>\n\t<p>x</p>\n</suspectlist>\n', '<p> in <suspectlist> (line 4)'),
				('<suspectlist>\n\t<suspect level="2"><name>Ed</name></suspect>\n</suspectlist>\n', '<name> in <suspect> (line 4)'),
				('<journal style="Case Book">\n\t<p>x</p>\n</journal>\n', 'style="Case Book" (a style is a name in styles.json, as "casebook") (line 3)'),
				('<journal>\n\t<suspect name="Ed" level="1"/>\n</journal>\n', '<suspect> in <journal> (line 4)'),
				('<journal kind="casebook">\n\t<p>x</p>\n</journal>\n', 'kind="…" on <journal> (line 3)'),
				('<message from="A" cc="B">\n\t<p>x</p>\n</message>\n', 'cc="…" on <message> (line 3)'),
				('<p>Kept <u>underlined</u>.</p>\n', '<u> in <p> (line 3)'),
				('<p class="x">Kept.</p>\n', 'class="…" on <p> (line 3)'),
				('<journal>\n\tLoose words\n</journal>\n', '“Loose words” (line 3)'),
				('<journal>\n\t<p note="a">x</p>\n</journal>\n', 'note="…" on <p> (line 4)'),
				('<email>\n\t<subject>Hi</subject>\n</email>\n', '<subject> in <email> (line 4)'),
				('<figure src="images/x.png" width="3cm"/>\n', 'width="3cm"'),
				('<footnotes>\n\t<note><p>x</p></note>\n</footnotes>\n', '<note> with no id (line 4)'),
				('<codeblock>x <b>y</b></codeblock>\n', '<b> in <codeblock> (line 3)'),
				('<dinkus>* * *</dinkus>\n', '“* * *”')):
			with self.subTest(body=body):
				self.assertIn(named, self.refused(body))

	def test_without_strict_the_rest_is_read(self):
		blocks = bookdoc.parse_xml(self.doc(
			'<p>Kept <u>underlined</u>.</p>\n<gizmo/>\n<dinkus/>\n'
			'<suspectlist><suspect name="Ed" level="many"><p>x</p></suspect></suspectlist>\n'))
		self.assertEqual(blocks, [
			{'type': 'body', 'runs': [('Kept underlined.', F())]}, {'type': 'dinkus'},
			{'type': 'suspects', 'suspects': [{'name': [('Ed', F())], 'level': 1, 'paras': [[('x', F())]]}]}])

	def test_a_file_that_isnt_well_formed_cant_be_read_at_all(self):
		for text, said in (
				(self.doc('<p>One.</p>\n<suspect>Two.<suspect>\n'), 'line 5'),
				(self.doc('<p>A&nbsp;B</p>\n'), 'undefined entity'),
				('<p>One.</p>\n<p>Two.</p>\n', 'junk after document element'),
				('<?xml version="1.0"?>\n<!DOCTYPE document [<!ENTITY a "b">]>\n<document/>\n', 'DOCTYPE')):
			with self.subTest(text=text), self.assertRaises(bookdoc.UnreadableDocument) as refused:
				bookdoc.parse_xml(text)
			self.assertIn(said, str(refused.exception))

	def test_every_character_of_the_text_counts(self):
		runs = [('  Two  spaces,\ta tab,\xa0a no-break space, a\nnew line, a \r and & < > " \' ', F())]
		blocks = [{'type': 'body', 'runs': runs, 'note': 'A "note"\non two lines\twith a tab & <more>'}]
		written = bookdoc.blocks_to_xml(blocks)
		self.assertIn('&#160;a no-break space', written)  # (written so it can be seen)
		self.assertEqual(written.count('\n'), 1)  # a block a line
		self.assertEqual(bookdoc.parse_xml(self.doc(written), strict=True), blocks)

	def test_characters_xml_cant_hold_are_left_out(self):
		written = bookdoc.document_xml([{'type': 'body', 'runs': [('a\x0bb\x00c\x1fd', F())]}])
		self.assertEqual(bookdoc.parse_xml(written), [{'type': 'body', 'runs': [('abcd', F())]}])

	def test_spacing_between_the_parts_of_a_box_doesnt_count(self):
		loose = self.doc('<message from="ALICE" to="BOB">\n\n\t\t<p>Hi.</p></message>\n<suspectlist> <suspect name="Ed" level="2">  <p>x</p></suspect> </suspectlist>\n')
		tidy = self.doc(
			'<message from="ALICE" to="BOB">\n\t<p>Hi.</p>\n</message>\n'
			'<suspectlist>\n\t<suspect name="Ed" level="2">\n\t\t<p>x</p>\n\t</suspect>\n</suspectlist>\n')
		self.assertEqual(bookdoc.parse_xml(loose, strict=True), bookdoc.parse_xml(tidy, strict=True))
		self.assertEqual(bookdoc.document_xml(bookdoc.parse_xml(loose)), tidy)

	def test_a_message_as_format_3_had_it_is_read_and_written_the_new_way(self):
		old = self.doc('<email>\n\t<from>ALICE <i>(work)</i></from>\n\t<to>BOB</to>\n\t<p>Hi.</p>\n</email>\n')
		new = self.doc('<message from="ALICE (work)" to="BOB">\n\t<p>Hi.</p>\n</message>\n')
		self.assertEqual(bookdoc.document_xml(bookdoc.parse_xml(old, strict=True)), new)

	def test_format_4_headers_and_casebooks_are_read_and_written_the_new_way(self):
		old = self.doc(
			'<chapter>One</chapter>\n<section>Two</section>\n'
			'<casebook>\n\t<title>Day <i>one</i></title>\n\t<p>x</p>\n</casebook>\n'
			'<journal>\n\t<subtitle>Monday</subtitle>\n\t<p>y</p>\n</journal>\n')
		new = self.doc(
			'<heading>One</heading>\n<subheading>Two</subheading>\n'
			'<journal style="casebook">\n\t<heading>Day <i>one</i></heading>\n\t<p>x</p>\n</journal>\n'
			'<journal>\n\t<subheading>Monday</subheading>\n\t<p>y</p>\n</journal>\n')
		self.assertEqual(bookdoc.document_xml(bookdoc.parse_xml(old, strict=True)), new)

	def test_a_journal_holds_headers_anywhere_and_names_its_style(self):
		blocks = [{'type': 'journal', 'style': 'casebook', 'blocks': [
			{'type': 'body', 'runs': [('x', F())]}, {'type': 'chapter', 'runs': [('Day ', F()), ('one', F('i'))]},
			{'type': 'section', 'runs': []}, {'type': 'body', 'runs': []}]}]
		written = bookdoc.blocks_to_xml(blocks)
		self.assertEqual(written, (
			'<journal style="casebook">\n\t<p>x</p>\n\t<heading>Day <i>one</i></heading>\n\t<subheading></subheading>\n'
			'\t<p></p>\n</journal>\n'))
		self.assertEqual(bookdoc.parse_xml(self.doc(written), strict=True), blocks)
		self.assertIsNone(bookdoc.parse_xml(self.doc('<journal style="journal"><p/></journal>\n'), strict=True)[0]['style'])

	def test_a_row_of_one_picture_is_just_a_picture(self):
		self.assertEqual(bookdoc.parse_xml(self.doc('<figurerow>\n\t<figure src="images/x.png" width="2.5in"/>\n</figurerow>\n')), [
			{'type': 'figure', 'src': 'images/x.png', 'runs': [], 'width_in': 2.5}])

	def test_html_saved_before_xml_is_read_too(self):
		blocks = bookdoc.parse_html(SAMPLE)
		page = bookdoc.document_html(blocks, 'Sample')
		self.assertFalse(bookdoc.xmlformat.is_xml(page))
		self.assertEqual(bookdoc.read_document(page, strict=True), blocks)
		self.assertTrue(bookdoc.xmlformat.is_xml(SAMPLE_XML))
		self.assertTrue(bookdoc.xmlformat.is_xml('\ufeff<document/>'))


class Page(unittest.TestCase):
	"""A document as a complete HTML page (document_html): what the print page is made from."""

	def setUp(self):
		self.folder = make_folder(self)
		self.styles = styles()
		self.page = self.make(bookdoc.parse_html(SAMPLE))

	def make(self, blocks, title='Fallback'):
		return bookdoc.document_html(blocks, title, base_dir=self.folder, styles=self.styles, senders=SENDERS)

	def test_page_is_what_the_writer_writes(self):
		self.assertEqual(bookdoc.body_of(self.page), bookdoc.blocks_to_html(bookdoc.parse_html(SAMPLE), self.folder, self.styles))
		self.assertEqual(bookdoc.parse_html(bookdoc.body_of(self.page)), bookdoc.parse_html(SAMPLE))

	def test_complete_page_linking_book_css(self):
		self.assertTrue(self.page.startswith('<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'))
		self.assertIn('<link rel="stylesheet" href="../book.css">', self.page)
		self.assertNotIn('<script', self.page)
		self.assertIn('<style id="sender-colors">\nbody div.message[data-from="alice"] { --sender: #b3261e;', self.page)
		self.assertTrue(self.page.endswith('</body>\n</html>\n'))

	def test_alt_fonts_are_the_next_choices_in_the_css(self):
		css = bookdoc.book_css()
		self.assertIn('body div.journal { font-family: "Courier Prime", "Courier New", monospace;', css)
		self.assertIn('body > h1 { font-family: "Courier Prime", "Courier New", monospace;', css)
		self.assertIn('body pre { font-family: "IBM Plex Mono", monospace;', css)  # (a style with none has just the generic)

	def test_a_journal_style_like_journal_takes_what_it_doesnt_set_from_it(self):
		css = bookdoc.book_css()
		casebook = bookdoc.load_styles()['blocks']['casebook']
		self.assertEqual((casebook['font'], casebook['background']), ('Courier Prime', '#e3d2ab'))
		self.assertIn('body div.journal[data-style="casebook"] { font-family: "Courier Prime", "Courier New", monospace;', css)
		self.assertIn('background: #e3d2ab;', css)
		# a journal's headers are its own, not the text's
		self.assertIn('body div.journal > h1 { font: inherit; font-weight: bold; text-align: center; }', css)
		self.assertIn('body div.journal > h1:has(+ h2) { margin-bottom: 0; }', css)
		# a style the styles don't have is journal's
		self.assertIs(bookdoc.styles.journal_style(self.styles, 'nonesuch'), self.styles['blocks']['journal'])

	def test_colors_by_name_or_hex_and_a_color_that_isnt_one_is_none(self):
		# ("default", say: the text's own color, no background, rather than something no export can use)
		import json
		import tempfile
		from pathlib import Path
		from unittest import mock
		with open(bookdoc.styles.STYLES_PATH, encoding='utf-8') as file:
			data = json.load(file)
		data['blocks']['casebook'].update(color='default', background='#e3d2ab')
		data['blocks']['suspects'].update(color='', background='Black', level_colors={'1': '#f0f', '4': 'fuchsia', '5': 'nope'})
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder) / 'styles.json'
			path.write_text(json.dumps(data), encoding='utf-8')
			with mock.patch.object(bookdoc.styles, 'STYLES_PATH', path):
				blocks = bookdoc.load_styles()['blocks']
		self.assertNotIn('color', blocks['casebook'])
		self.assertEqual(blocks['casebook']['background'], '#e3d2ab')
		self.assertNotIn('color', blocks['suspects'])
		# a color may be a CSS name or #rgb too: all come out #rrggbb, for the exports
		self.assertEqual(blocks['suspects']['background'], '#000000')
		self.assertEqual(blocks['suspects']['level_colors'], {'1': '#ff00ff', '4': '#ff00ff'})
		bookdoc.html_to_rtf(SAMPLE, styles={'blocks': blocks, **{k: v for k, v in data.items() if k != 'blocks'}})

	def test_title_is_the_document_name(self):
		self.assertIn('<title>Fallback</title>', self.page)  # not the chapter header, which is in the body
		self.assertIn('<title>Fish &amp; Chips</title>', self.make(bookdoc.parse_html('<h1>Other</h1>'), title='Fish & Chips'))

	def test_message_tagged_with_its_sender_for_book_css(self):
		self.assertIn('<div class="message" data-from="alice">', self.page)
		self.assertEqual(self.page.count('data-from='), 2)  # the message, and its rule in the head

	def test_picture_row_given_its_layout(self):
		# wide.png is 2:1 and tall.png 1:2, so at one height across 6.25in (6.5in less one gap): 5in and 1.25in
		self.assertIn(
			'<div class="figure-row" style="grid-template-columns: minmax(0, 5fr) minmax(0, 1.25fr); width: 6.5in">',
			self.page)

	def test_empty_document_is_one_empty_paragraph(self):
		self.assertEqual(bookdoc.body_of(self.make([])), '<p></p>\n')


class RowWidths(unittest.TestCase):
	def setUp(self):
		self.folder = make_folder(self)
		self.styles = styles()

	def widths(self, *figures):
		return bookdoc.row_widths(
			[{'src': src, 'width_in': width} for src, width in figures], self.folder, self.styles)

	def test_all_one_height_filling_the_column(self):
		self.assertEqual(self.widths(('images/wide.png', None), ('images/tall.png', None)), [5.0, 1.25])

	def test_one_without_a_width_makes_them_all_one_height(self):
		self.assertEqual(self.widths(('images/wide.png', 2), ('images/tall.png', None)), [5.0, 1.25])

	def test_own_widths_kept(self):
		self.assertEqual(self.widths(('images/wide.png', 2), ('images/tall.png', 1)), [2, 1])

	def test_own_widths_shrunk_together_to_fit(self):
		self.assertEqual(self.widths(('images/wide.png', 4), ('images/tall.png', 4)), [3.125, 3.125])

	def test_unreadable_picture_counts_as_square(self):
		self.assertEqual(self.widths(('images/gone.png', None), ('images/wide.png', None)), [6.25 / 3, 6.25 * 2 / 3])


class Typography(unittest.TestCase):
	"""What the importer and the exports do to text, as the editor does when it is typed."""

	def test_thin_space_between_touching_quotes(self):
		space = bookdoc.space_quotes
		self.assertEqual(space([('“‘Hi,’ he said.”', F())]), [('“ ‘Hi,’ he said.”', F())])
		self.assertEqual(space([('“ ‘Hi’ ”', F())]), [('“ ‘Hi’ ”', F())])  # already spaced
		self.assertEqual(space([('He said “', F()), ('‘no’', F('i'))]), [('He said “', F()), (' ‘no’', F('i'))])
		self.assertEqual(space([('“‘', F({'code'}))]), [('“‘', F({'code'}))])  # code is left alone

	def test_spaces_at_the_edges_of_bold_and_italic_made_plain(self):
		plain = bookdoc.plain_edge_spaces
		self.assertEqual(plain([('bold ', F('b')), ('text', F())]), [('bold', F('b')), (' text', F())])
		self.assertEqual(plain([('two words', F('i'))]), [('two words', F('i'))])
		self.assertEqual(plain([('a', F('i')), (' ', F('i')), ('b', F('i'))]), [('a b', F('i'))])

	def test_rtf_text(self):
		self.assertEqual(_escape_text('T-junction, well-known'), 'T\\_junction, well-known')
		self.assertEqual(_escape('{a\\b}\tc\nd'), '\\{a\\\\b\\}\\tab c\\line d')
		self.assertEqual(_escape('é😀'), '\\u233?\\u-10179?\\u-8704?')  # beyond 16 bits: a surrogate pair


if __name__ == '__main__':
	unittest.main()
