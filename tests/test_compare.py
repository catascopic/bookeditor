"""Comparing two versions of a document, word by word."""
import unittest

import bookdoc
from bookdoc.compare import compare, compare_lines, compare_text, markup_pieces, paragraphs, summary, words
from tests.support import SAMPLE
from tests.test_app import ServerTest


def ops(parts):
	return [(part['op'], part['text']) for part in parts]


class Words(unittest.TestCase):
	def test_words_spaces_and_punctuation_apart(self):
		self.assertEqual(words('Don’t stop, Bob.'), ['Don’t', ' ', 'stop', ',', ' ', 'Bob', '.'])

	def test_a_changed_word_is_shown_taken_out_and_put_in(self):
		self.assertEqual(ops(compare_text('The quick brown fox.', 'The quick red fox.')), [
			('same', 'The quick '), ('del', 'brown'), ('ins', 'red'), ('same', ' fox.')])

	def test_punctuation_alone(self):
		self.assertEqual(ops(compare_text('Yes.', 'Yes!')), [('same', 'Yes'), ('del', '.'), ('ins', '!')])


class Paragraphs(unittest.TestCase):
	def test_every_shape_read_as_text_in_order(self):
		listed = paragraphs(bookdoc.parse_html(SAMPLE))
		self.assertEqual([label for label, _ in listed], [
			'Chapter', 'Section', '', '', '', '', '', 'Code', 'Picture', 'Picture', 'Picture', 'Picture',
			'Journal', 'Journal', 'Message', 'Message', 'Message', 'Casebook', 'Casebook', 'Casebook', 'Casebook', 'Casebook',
			'Suspect', 'Suspect', 'Suspect', 'Suspect', 'Suspect', '',
			'Footnote', 'Footnote', 'Footnote', 'Footnote', 'Footnote', 'Footnote'])
		self.assertIn(('', 'Plain text, bold, italic, both and inline code.[1]'), listed)  # formatting left out
		self.assertIn(('Message', 'From: ALICE   To: BOB'), listed)
		self.assertIn(('Casebook', '1. The Jimmy Buffett Incident'), listed)
		self.assertIn(('Casebook', 'Background: Clay hums.[5]'), listed)
		self.assertIn(('Suspect', 'Sarah & “Co.” ★★★'), listed)
		self.assertIn(('Suspect', 'Probably knows the truth.'), listed)
		self.assertIn(('Picture', 'wide.png: A wide picture, three inches across.[3]'), listed)
		self.assertIn(('Code', 'for (i = 0; i < 10; i++) {\n\tprint("a \\\\ b & {c}")[2]\n}'), listed)
		self.assertIn(('Footnote', '3. A note of two paragraphs, with italics.'), listed)


class Compare(unittest.TestCase):
	def rows(self, old, new):
		return [(row['kind'], ops(row['parts'])) for row in compare(bookdoc.parse_html(old), bookdoc.parse_html(new))]

	def test_the_same(self):
		self.assertEqual(self.rows('<p>One.</p><p>Two.</p>', '<p>One.</p><p>Two.</p>'), [
			('same', [('same', 'One.')]), ('same', [('same', 'Two.')])])

	def test_added_removed_and_changed_paragraphs_lined_up(self):
		self.assertEqual(self.rows(
			'<p>Kept.</p><p>The fox jumps over the dog.</p><p>Gone entirely, this one.</p><p>End.</p>',
			'<p>Kept.</p><p>Brand new.</p><p>The fox leaps over the dog.</p><p>End.</p>'), [
			('same', [('same', 'Kept.')]),
			('added', [('ins', 'Brand new.')]),
			('changed', [('same', 'The fox '), ('del', 'jumps'), ('ins', 'leaps'), ('same', ' over the dog.')]),
			('removed', [('del', 'Gone entirely, this one.')]),
			('same', [('same', 'End.')])])

	def test_formatting_alone_is_no_change(self):
		self.assertEqual(self.rows('<p>A <em>word</em>.</p>', '<p>A <strong>word</strong>.</p>'), [('same', [('same', 'A word.')])])

	def test_a_paragraph_moved_into_a_box(self):
		rows = compare(bookdoc.parse_html('<p>Hello there.</p>'), bookdoc.parse_html('<div class="journal"><p>Hello there.</p></div>'))
		self.assertEqual([(row['kind'], row['label']) for row in rows], [('same', 'Journal')])  # the words are the same

	def test_summary(self):
		rows = compare(bookdoc.parse_html('<p>The fox jumps.</p><p>Gone now.</p>'), bookdoc.parse_html('<p>The fox leaps high.</p>'))
		self.assertEqual(summary(rows), {'changed': 1, 'added': 0, 'removed': 1, 'words_added': 2, 'words_removed': 3})


class CompareXml(unittest.TestCase):
	def test_tags_and_entities_are_pieces_of_their_own(self):
		self.assertEqual(
			markup_pieces('<p>A &amp; <i>b</i>.<footnote id="x"/></p>'),
			['<p>', 'A', ' ', '&amp;', ' ', '<i>', 'b', '</i>', '.', '<footnote id="x"/>', '</p>'])

	def test_formatting_shows_as_tags_put_in(self):
		rows = compare_lines('<chapter>One</chapter>\n<p>The quick fox.</p>\n', '<chapter>One</chapter>\n<p>The <i>quick</i> fox.</p>\n')
		self.assertEqual([(row['kind'], ops(row['parts'])) for row in rows], [
			('same', [('same', '<chapter>One</chapter>')]),
			('changed', [('same', '<p>The '), ('ins', '<i>'), ('same', 'quick'), ('ins', '</i>'), ('same', ' fox.</p>')])])
		self.assertEqual(summary(rows)['words_added'], 0)  # tags aren't words

	def test_lines_added_and_removed(self):
		rows = compare_lines('<p>Kept.</p>\n<dinkus/>\n', '<p>Kept.</p>\n<p>Brand new line here.</p>\n')
		self.assertEqual([row['kind'] for row in rows], ['same', 'removed', 'added'])


class CompareVersions(ServerTest):
	"""Through the server: two versions, or one and the document as it is now."""

	def setUp(self):
		if not bookdoc.versions.git_installed():
			self.skipTest('Git is not installed')
		super().setUp()
		self.a = self.create('A', '<p>One.</p>')

	def version(self, doc_id, message=''):
		return self.client.post(f'/api/version/{doc_id}', json={'message': message}).get_json()

	def compared(self, which, to='now'):
		response = self.client.get(f'/api/compare/{self.a}?from={which}&to={to}')
		self.assertEqual(response.status_code, 200)
		return response.get_json()

	def test_a_version_and_now_and_two_versions(self):
		first = self.version(self.a, 'One')['version']
		self.save(self.a, '<p>One more.</p>')
		second = self.version(self.a, 'Two')['version']
		self.save(self.a, '<p>One more time.</p>')
		self.assertEqual(self.compared(first['id'])['rows'], [
			{'kind': 'changed', 'label': '', 'parts': [{'op': 'same', 'text': 'One'}, {'op': 'ins', 'text': ' more time'}, {'op': 'same', 'text': '.'}]}])
		self.assertEqual(self.compared(first['id'], second['id'])['summary'], {
			'changed': 1, 'added': 0, 'removed': 0, 'words_added': 1, 'words_removed': 0})
		self.assertEqual(self.compared(second['id'], second['id'])['summary']['changed'], 0)

	def test_as_xml(self):
		first = self.version(self.a)['version']
		self.save(self.a, '<p><strong>One.</strong></p>')
		text = self.client.get(f'/api/compare/{self.a}?from={first["id"]}&to=now').get_json()
		xml = self.client.get(f'/api/compare/{self.a}?from={first["id"]}&to=now&as=xml').get_json()
		self.assertEqual(text['summary']['changed'], 0)  # as text, the words are the same
		self.assertEqual(xml['rows'], [{'kind': 'changed', 'label': '', 'parts': [
			{'op': 'same', 'text': '<p>'}, {'op': 'ins', 'text': '<b>'}, {'op': 'same', 'text': 'One.'},
			{'op': 'ins', 'text': '</b>'}, {'op': 'same', 'text': '</p>'}]}])

	def test_no_such_version(self):
		self.version(self.a)
		for query in ('from=abc', 'from=' + '0' * 40, ''):
			with self.subTest(query=query):
				self.assertEqual(self.client.get(f'/api/compare/{self.a}?{query}').status_code, 404)



if __name__ == '__main__':
	unittest.main()
