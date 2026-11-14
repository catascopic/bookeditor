"""Comparing two versions of a chapter, word by word."""
import unittest

import bookdoc
from bookdoc.compare import compare, compare_text, paragraphs, summary, words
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
			'Journal', 'Journal', 'Email', 'Email', 'Email', '', 'Footnote', 'Footnote', 'Footnote', 'Footnote'])
		self.assertIn(('', 'Plain text, bold, italic, both and inline code.[1]'), listed)  # formatting left out
		self.assertIn(('Email', 'From: ALICE   To: BOB'), listed)
		self.assertIn(('Picture', 'wide.png: A wide picture, three inches across.[2]'), listed)
		self.assertIn(('Footnote', '2. A note of two paragraphs, with italics.'), listed)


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


class CompareVersions(ServerTest):
	"""Through the server: two versions, or one and the chapter as it is now."""

	def setUp(self):
		if not bookdoc.versions.git_installed():
			self.skipTest('Git is not installed')
		super().setUp()
		self.a = self.create('A', '<p>One.</p>')

	def version(self, chapter_id, message=''):
		return self.client.post(f'/api/version/{chapter_id}', json={'message': message}).get_json()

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

	def test_no_such_version(self):
		self.version(self.a)
		for query in ('from=abc', 'from=' + '0' * 40, ''):
			with self.subTest(query=query):
				self.assertEqual(self.client.get(f'/api/compare/{self.a}?{query}').status_code, 404)



if __name__ == '__main__':
	unittest.main()
