"""The server, as the editor uses it, in a documents folder of its own."""
import contextlib
import io
import os
import unittest
from unittest import mock

import app
import bookdoc
from tests.support import SAMPLE, make_folder, png, rtf_parser_or_skip


class ServerTest(unittest.TestCase):
	def setUp(self):
		self.folder = make_folder(self)
		original = app.docs_dir
		app.docs_dir = self.folder
		self.addCleanup(setattr, app, 'docs_dir', original)
		self.client = app.app.test_client()

	def save(self, name, html=SAMPLE, new=False):
		return self.client.put(f'/api/doc/{name}' + ('?new=1' if new else ''), data=html.encode('utf-8'))

	def leftovers(self):
		return sorted(path.name for path in self.folder.iterdir() if path.name.endswith('.tmp'))


class Documents(ServerTest):
	def test_save_then_open_gives_the_blocks_back(self):
		self.assertEqual(self.save('Sample.html').status_code, 200)
		opened = self.client.get('/api/doc/Sample.html').get_data(as_text=True)
		self.assertEqual(bookdoc.parse_html(opened), bookdoc.parse_html(SAMPLE))

	def test_opening_and_saving_changes_nothing(self):
		self.save('Sample.html')
		before = (self.folder / 'Sample.html').read_bytes()
		self.save('Sample.html', self.client.get('/api/doc/Sample.html').get_data(as_text=True))
		self.assertEqual((self.folder / 'Sample.html').read_bytes(), before)

	def test_saved_file_and_book_css(self):
		self.save('Sample.html')
		saved = (self.folder / 'Sample.html').read_text(encoding='utf-8')
		self.assertIn('<title>The Sample Chapter</title>', saved)
		self.assertIn('<link rel="stylesheet" href="book.css">', saved)
		self.assertIn('div.email[data-from="alice"]', (self.folder / 'book.css').read_text(encoding='utf-8'))
		self.assertEqual(self.leftovers(), [])

	def test_new_document_never_overwrites_one(self):
		self.assertEqual(self.save('Mine.html', '<p>First.</p>', new=True).status_code, 200)
		self.assertEqual(self.save('Mine.html', '<p>Second.</p>', new=True).status_code, 409)
		self.assertIn('First.', (self.folder / 'Mine.html').read_text(encoding='utf-8'))

	def test_what_the_format_cant_hold_is_refused_and_said_why(self):
		self.save('Mine.html', '<p>Before.</p>')
		before = (self.folder / 'Mine.html').read_bytes()
		response = self.save('Mine.html', '<p>After.</p><table><tr><td>A cell</td></tr></table>')
		self.assertEqual(response.status_code, 400)
		self.assertIn('<table>', response.get_json()['error'])  # shown by the editor
		self.assertEqual((self.folder / 'Mine.html').read_bytes(), before)
		self.assertEqual(self.save('New.html', '<div>Loose</div>', new=True).status_code, 400)
		self.assertFalse((self.folder / 'New.html').exists())

	def test_unusable_names_refused(self):
		for name in ('.hidden.html', 'a%3Cb%3E.html', 'notes.txt', 'x.html.bak'):
			with self.subTest(name=name):
				self.assertEqual(self.client.get(f'/api/doc/{name}').status_code, 400)
				self.assertEqual(self.save(name).status_code, 400)
		self.assertNotEqual(self.client.get('/api/doc/..%2Fapp.html').status_code, 200)

	def test_missing_document(self):
		self.assertEqual(self.client.get('/api/doc/Nothing.html').status_code, 404)

	def test_list_html_files_by_name(self):
		for name in ('b.html', 'A.html', 'c.html'):
			self.save(name, '<p>x</p>')
		files = self.client.get('/api/files').get_json()['files']
		self.assertEqual(files, ['A.html', 'b.html', 'c.html'])

	def test_rename(self):
		self.save('One.html', '<p>Untitled text.</p>')
		self.assertEqual(self.client.post('/api/rename/One.html?to=Two.html').status_code, 200)
		self.assertFalse((self.folder / 'One.html').exists())
		self.assertIn('<title>Two</title>', (self.folder / 'Two.html').read_text(encoding='utf-8'))  # no header: the name
		self.save('Three.html', '<p>x</p>')
		self.assertEqual(self.client.post('/api/rename/Two.html?to=Three.html').status_code, 409)
		# only the capitals changed: the same file on Windows, which is no clash
		self.assertEqual(self.client.post('/api/rename/Two.html?to=two.html').status_code, 200)
		self.assertIn('two.html', os.listdir(self.folder))

	def test_file_that_cant_be_read_stays_put_when_renamed(self):
		(self.folder / 'Odd.html').write_text('<p>Kept.</p><table><tr><td>A cell</td></tr></table>', encoding='utf-8')
		self.assertEqual(self.client.post('/api/rename/Odd.html?to=Even.html').status_code, 400)
		self.assertIn('<table>', (self.folder / 'Odd.html').read_text(encoding='utf-8'))
		self.assertFalse((self.folder / 'Even.html').exists())


class Exports(ServerTest):
	def setUp(self):
		super().setUp()
		self.save('Sample.html')

	def test_each_format(self):
		for kind, media_type, start in (
				('html', 'text/html', b'<!DOCTYPE html>'), ('docx', bookdoc.DOCX_TYPE, b'PK'), ('rtf', 'application/rtf', b'{\\rtf1')):
			with self.subTest(kind=kind):
				response = self.client.post(f'/api/export/Sample.html?format={kind}')
				self.assertEqual(response.status_code, 200)
				self.assertEqual(response.mimetype, media_type)
				self.assertTrue(response.data.startswith(start))

	def test_unknown_format_or_document(self):
		self.assertEqual(self.client.post('/api/export/Sample.html?format=pdf').status_code, 400)
		self.assertEqual(self.client.post('/api/export/Nothing.html?format=rtf').status_code, 404)

	def test_print_view(self):
		response = self.client.get('/print/Sample.html')
		self.assertEqual(response.status_code, 200)
		self.assertIn(b'print()', response.data)


class Pictures(ServerTest):
	def upload(self, data, name='photo.png'):
		return self.client.post(f'/api/image?name={name}', data=data)

	def test_stored_once_and_named_apart(self):
		self.assertEqual(self.upload(png(10, 10)).get_json(), {'src': 'images/photo.png'})
		self.assertEqual(self.upload(png(10, 10)).get_json(), {'src': 'images/photo.png'})  # the same picture again
		self.assertEqual(self.upload(png(20, 10)).get_json(), {'src': 'images/photo-2.png'})
		with self.client.get('/images/photo-2.png') as response:
			self.assertEqual(response.data, png(20, 10))

	def test_only_png_and_jpeg(self):
		self.assertEqual(self.upload(b'GIF89a....', 'x.gif').status_code, 415)


class Senders(ServerTest):
	def test_only_well_formed_senders_kept(self):
		sent = [{'name': ' Bob ', 'color': '#ABCDEF'}, {'name': '', 'color': '#000000'}, {'name': 'X', 'color': 'red'}, 'junk']
		self.assertEqual(self.client.put('/api/senders', json=sent).get_json(), {'senders': [{'name': 'Bob', 'color': '#abcdef'}]})
		self.assertEqual(self.client.get('/api/senders').get_json(), {'senders': [{'name': 'Bob', 'color': '#abcdef'}]})
		self.assertIn('div.email[data-from="bob"]', (self.folder / 'book.css').read_text(encoding='utf-8'))


class Import(ServerTest):
	def test_rtf_import(self):
		rtf_parser_or_skip(self)
		rtf = bookdoc.html_to_rtf('<h1>Imported</h1>\n<p>Some text.</p>', base_dir=self.folder)
		result = self.client.post('/api/import?name=chapter.rtf', data=rtf.encode('ascii')).get_json()
		self.assertEqual(result['html'], '<h1>Imported</h1>\n<p>Some text.</p>\n')
		self.assertIn('2 paragraphs', result['report']['summary'])
		self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ['images', 'senders.json'])  # nothing saved


class LockedFiles(ServerTest):
	"""Windows refuses to replace a file another program has open, as when book.css is locked."""

	def setUp(self):
		super().setUp()
		patcher = mock.patch.object(app, 'REPLACE_WAIT', 0)
		patcher.start()
		self.addCleanup(patcher.stop)

	def locked(self, name, times=None):
		"""A patch for os.replace refusing files called name (always, or the first few times),
		and the list of the refusals."""
		replace, refused = os.replace, []

		def locked_replace(source, target):
			if os.path.basename(target) == name and (times is None or len(refused) < times):
				refused.append(target)
				raise PermissionError(13, 'The process cannot access the file', str(target))
			return replace(source, target)
		return mock.patch.object(app.os, 'replace', locked_replace), refused

	def test_locked_for_good_raises_and_leaves_nothing_behind(self):
		lock, refused = self.locked('a.txt')
		with lock, self.assertRaises(PermissionError):
			app.write_atomic(self.folder / 'a.txt', 'x')
		self.assertEqual(len(refused), app.REPLACE_TRIES)
		self.assertFalse((self.folder / 'a.txt').exists())
		self.assertEqual(self.leftovers(), [])

	def test_locked_for_a_moment_is_written(self):
		lock, refused = self.locked('b.txt', times=3)
		with lock:
			app.write_atomic(self.folder / 'b.txt', 'hello')
		self.assertEqual(len(refused), 3)
		self.assertEqual((self.folder / 'b.txt').read_text(), 'hello')
		self.assertEqual(self.leftovers(), [])

	def test_locked_book_css_does_not_fail_a_save(self):
		lock, _ = self.locked('book.css')
		with lock, contextlib.redirect_stdout(io.StringIO()) as said:
			self.assertEqual(self.save('Sample.html').status_code, 200)
			self.assertEqual(self.client.put('/api/senders', json=[]).status_code, 200)
		self.assertIn('book.css', said.getvalue())
		self.assertTrue((self.folder / 'Sample.html').exists())
		self.assertFalse((self.folder / 'book.css').exists())
		self.assertEqual(self.leftovers(), [])

	def test_book_css_written_on_the_next_save(self):
		lock, _ = self.locked('book.css')
		with lock, contextlib.redirect_stdout(io.StringIO()):
			self.save('Sample.html')
		self.save('Sample.html')
		self.assertTrue((self.folder / 'book.css').exists())


if __name__ == '__main__':
	unittest.main()
