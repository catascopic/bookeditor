"""The server, as the editor uses it, in a documents folder of its own."""
import contextlib
import io
import os
import unittest
from unittest import mock

import app
import bookdoc
from tests.support import PICTURES, SAMPLE, SAMPLE_XML, make_folder, png, rtf_parser_or_skip

documents = bookdoc.documents


class ServerTest(unittest.TestCase):
	def setUp(self):
		self.folder = make_folder(self)
		original = app.docs_dir
		app.docs_dir = self.folder
		self.addCleanup(setattr, app, 'docs_dir', original)
		self.client = app.app.test_client()

	def new_id(self):
		return self.client.post('/api/new').get_json()['id']

	def save(self, doc_id, html=SAMPLE, name=None):
		"""Save a document as the editor does: a new one (given a name) or one already saved."""
		query = f'?new=1&name={name}' if name is not None else ''
		return self.client.put(f'/api/doc/{doc_id}{query}', data=html.encode('utf-8'))

	def create(self, name, html=SAMPLE):
		"""A new document, saved under name, with the sample's pictures in its folder; its ID."""
		doc_id = self.new_id()
		for picture, size in PICTURES.items():
			(self.folder / doc_id / 'images').mkdir(parents=True, exist_ok=True)
			(self.folder / doc_id / 'images' / picture).write_bytes(png(*size))
		self.assertEqual(self.save(doc_id, html, name).status_code, 200)
		return doc_id

	def file(self, doc_id, name='document.xml'):
		return (self.folder / doc_id / name).read_text(encoding='utf-8')

	def leftovers(self):
		return sorted(path.name for path in self.folder.rglob('*.tmp'))


class Documents(ServerTest):
	def test_save_then_open_gives_the_blocks_back(self):
		doc_id = self.create('Sample')
		opened = self.client.get(f'/api/doc/{doc_id}').get_data(as_text=True)
		self.assertEqual(bookdoc.parse_document(opened), bookdoc.parse_document(SAMPLE))

	def test_opening_and_saving_changes_nothing(self):
		doc_id = self.create('Sample')
		before = [self.file(doc_id, name) for name in ('document.xml', 'senders.txt', 'name.txt')]
		self.save(doc_id, self.client.get(f'/api/doc/{doc_id}').get_data(as_text=True))
		self.assertEqual([self.file(doc_id, name) for name in ('document.xml', 'senders.txt', 'name.txt')], before)

	def test_a_document_is_a_folder_named_by_its_id(self):
		doc_id = self.create('Sample')
		self.assertTrue(documents.is_id(doc_id))
		self.assertEqual(sorted(path.name for path in (self.folder / doc_id).iterdir()),
			['document.xml', 'images', 'name.txt', 'senders.txt'])
		self.assertEqual(self.file(doc_id), SAMPLE_XML)
		self.assertEqual(self.file(doc_id, 'name.txt'), 'Sample\n')
		self.assertEqual(self.file(doc_id, 'senders.txt'), '#b3261e  ALICE\n')
		self.assertNotIn('data-from', (self.folder / 'book.css').read_text(encoding='utf-8'))  # colors are each document's own
		self.assertEqual(self.leftovers(), [])

	def test_new_document_never_overwrites_one(self):
		doc_id = self.create('Mine', '<p>First.</p>')
		self.assertEqual(self.save(doc_id, '<p>Second.</p>', name='Other').status_code, 409)  # that ID is taken
		self.assertEqual(self.save(self.new_id(), '<p>Second.</p>', name='mine').status_code, 409)  # that name is taken
		self.assertIn('First.', self.file(doc_id))
		self.assertEqual(len(documents.list_documents(self.folder)), 1)

	def test_what_the_format_cant_hold_is_refused_and_said_why(self):
		doc_id = self.create('Mine', '<p>Before.</p>')
		before = self.file(doc_id)
		response = self.save(doc_id, '<p>After.</p><table><tr><td>A cell</td></tr></table>')
		self.assertEqual(response.status_code, 400)
		self.assertIn('<table>', response.get_json()['error'])  # shown by the editor
		self.assertEqual(self.file(doc_id), before)
		other = self.new_id()
		self.assertEqual(self.save(other, '<div>Loose</div>', name='New').status_code, 400)
		self.assertFalse((self.folder / other).exists())

	def test_unusable_ids_and_names_refused(self):
		for bad_id in ('notanid', 'ABCDEF12', '1234567', '..%2Fapp'):
			with self.subTest(bad_id=bad_id):
				self.assertIn(self.client.get(f'/api/doc/{bad_id}').status_code, (400, 404))
				self.assertIn(self.save(bad_id, name='Fine').status_code, (400, 404, 405))
		for bad_name in ('', '.hidden', 'a%2Fb', 'a%3Cb%3E'):
			with self.subTest(bad_name=bad_name):
				self.assertEqual(self.save(self.new_id(), name=bad_name).status_code, 400)
		self.assertEqual(documents.list_documents(self.folder), [])

	def test_entry_styles_are_journal_and_those_like_it(self):
		styles = self.client.get('/api/entry-styles').get_json()['styles']
		self.assertEqual(styles[0], 'journal')
		self.assertIn('casebook', styles)
		self.assertNotIn('message', styles)

	def test_missing_document(self):
		self.assertEqual(self.client.get('/api/doc/0123abcd').status_code, 404)
		self.assertEqual(self.save('0123abcd').status_code, 404)  # not new, and not there

	def test_list_documents_by_name(self):
		ids = {name: self.create(name, '<p>x</p>') for name in ('b', 'A', 'c')}
		self.client.post(f'/api/image?doc={self.new_id()}&name=x.png', data=png(5, 5))  # a picture but no document yet
		listed = self.client.get('/api/files').get_json()['documents']
		self.assertEqual(listed, [{'id': ids[name], 'name': name} for name in ('A', 'b', 'c')])

	def test_rename_changes_only_the_name(self):
		doc_id = self.create('One', '<p>Untitled text.</p>')
		self.assertEqual(self.client.post(f'/api/rename/{doc_id}?to=Two').status_code, 200)
		self.assertEqual(self.file(doc_id, 'name.txt'), 'Two\n')  # the same folder, under the same ID
		self.assertEqual(self.file(doc_id), bookdoc.document_xml(bookdoc.parse_html('<p>Untitled text.</p>')))  # untouched
		self.create('Three', '<p>x</p>')
		self.assertEqual(self.client.post(f'/api/rename/{doc_id}?to=three').status_code, 409)
		self.assertEqual(self.client.post(f'/api/rename/{doc_id}?to=two').status_code, 200)  # its own name, recapitalized
		self.assertEqual(documents.read_name(self.folder / doc_id), 'two')

	def test_a_file_edited_by_hand_into_something_unknown_isnt_opened(self):
		doc_id = self.create('Odd', '<p>Kept.</p>')
		odd = self.file(doc_id).replace('<p>Kept.</p>\n', '<p>Kept.</p>\n<gizmo/>\n')
		(self.folder / doc_id / 'document.xml').write_text(odd, encoding='utf-8')
		for response in (
				self.client.get(f'/api/doc/{doc_id}'), self.client.post(f'/api/export/{doc_id}?format=rtf'),
				self.client.get(f'/print/{doc_id}')):
			self.assertEqual(response.status_code, 400)
			self.assertIn('<gizmo> (line 4)', response.get_json()['error'])  # shown by the editor
		self.assertEqual(self.file(doc_id), odd)  # nothing is lost: it is there to put right
		self.assertEqual(self.client.post(f'/api/rename/{doc_id}?to=Even').status_code, 200)  # (which needs no reading)
		(self.folder / doc_id / 'document.xml').write_text(odd.replace('</p>', ''), encoding='utf-8')
		self.assertIn('well-formed', self.client.get(f'/api/doc/{doc_id}').get_json()['error'])


class Exports(ServerTest):
	def setUp(self):
		super().setUp()
		self.doc_id = self.create('Sample')

	def test_each_format(self):
		for kind, media_type, start in (
				('html', 'text/html', b'<!DOCTYPE html>'), ('docx', bookdoc.DOCX_TYPE, b'PK'), ('rtf', 'application/rtf', b'{\\rtf1'),
				('md', 'text/markdown', b'# The Sample Chapter\n')):
			with self.subTest(kind=kind):
				response = self.client.post(f'/api/export/{self.doc_id}?format={kind}')
				self.assertEqual(response.status_code, 200)
				self.assertEqual(response.mimetype, media_type)
				self.assertTrue(response.data.startswith(start))

	def test_pictures_come_from_the_documents_folder(self):
		page = self.client.post(f'/api/export/{self.doc_id}?format=html').get_data(as_text=True)
		self.assertEqual(page.count('src="data:image/png;base64,'), 4)

	def test_unknown_format_or_document(self):
		self.assertEqual(self.client.post(f'/api/export/{self.doc_id}?format=pdf').status_code, 400)
		self.assertEqual(self.client.post('/api/export/0123abcd?format=rtf').status_code, 404)

	def test_print_view(self):
		response = self.client.get(f'/print/{self.doc_id}')
		self.assertEqual(response.status_code, 200)
		self.assertIn(b'print()', response.data)


class Pictures(ServerTest):
	def upload(self, doc_id, data, name='photo.png'):
		return self.client.post(f'/api/image?doc={doc_id}&name={name}', data=data)

	def test_stored_in_the_documents_folder_once_and_named_apart(self):
		doc_id = self.new_id()  # a document not saved yet has a folder for its pictures
		self.assertEqual(self.upload(doc_id, png(10, 10)).get_json(), {'src': 'images/photo.png'})
		self.assertEqual(self.upload(doc_id, png(10, 10)).get_json(), {'src': 'images/photo.png'})  # the same picture again
		self.assertEqual(self.upload(doc_id, png(20, 10)).get_json(), {'src': 'images/photo-2.png'})
		with self.client.get(f'/doc/{doc_id}/images/photo-2.png') as response:
			self.assertEqual(response.data, png(20, 10))
		self.assertTrue((self.folder / doc_id / 'images' / 'photo.png').exists())

	def test_only_png_and_jpeg_and_only_into_a_document(self):
		self.assertEqual(self.upload(self.new_id(), b'GIF89a....', 'x.gif').status_code, 415)
		self.assertEqual(self.client.post('/api/image?name=x.png', data=png(5, 5)).status_code, 400)


class Senders(ServerTest):
	"""The message colors are each document's own, in senders.txt in its folder."""

	def table(self, doc_id):
		return self.client.get(f'/api/doc/{doc_id}/senders').get_json()['senders']

	def test_only_well_formed_senders_kept(self):
		sent = [{'name': ' Bob ', 'color': '#ABCDEF'}, {'name': '', 'color': '#000000'}, {'name': 'X', 'color': 'red'}, 'junk']
		doc_id = self.create('A', bookdoc.senders_script(sent) + '<p>x</p>')
		self.assertEqual(self.table(doc_id), [{'name': 'Bob', 'color': '#abcdef'}])
		self.assertEqual(self.file(doc_id, 'senders.txt'), '#abcdef  Bob\n')
		self.assertNotIn('abcdef', self.file(doc_id))  # the colors are in senders.txt alone

	def test_senders_txt_can_be_edited_by_hand(self):
		doc_id = self.create('A', '<p>x</p>')
		(self.folder / doc_id / 'senders.txt').write_text(
			'#B3261E   ALICE\n\nnot a sender\n#1a5fb4 Bob  Smith  \n', encoding='utf-8')
		self.assertEqual(self.table(doc_id), [{'name': 'ALICE', 'color': '#b3261e'}, {'name': 'Bob  Smith', 'color': '#1a5fb4'}])
		opened = self.client.get(f'/api/doc/{doc_id}').get_data(as_text=True)
		self.assertEqual(bookdoc.parse_document(opened)[1], self.table(doc_id))

	def test_each_document_has_its_own_table(self):
		a = self.create('A', bookdoc.senders_script([{'name': 'Bob', 'color': '#111111'}]) + '<p>x</p>')
		b = self.create('B', bookdoc.senders_script([{'name': 'Bob', 'color': '#222222'}]) + '<p>x</p>')
		self.assertEqual(self.table(a), [{'name': 'Bob', 'color': '#111111'}])
		self.assertEqual(self.table(b), [{'name': 'Bob', 'color': '#222222'}])
		self.assertEqual(self.client.get('/api/doc/0123abcd/senders').status_code, 404)

	def test_a_save_without_a_table_keeps_the_colors(self):
		doc_id = self.create('A')
		self.save(doc_id, '<p>Only blocks.</p>')
		self.assertEqual(self.table(doc_id), [{'name': 'ALICE', 'color': '#b3261e'}])

	def test_a_name_cannot_close_the_style(self):
		name = '</script></style><b>'
		doc_id = self.create('A', bookdoc.senders_script([{'name': name, 'color': '#111111'}]) + '<p>x</p>')
		page = self.client.post(f'/api/export/{doc_id}?format=html').get_data(as_text=True)
		self.assertNotIn(name, page)
		self.assertEqual(self.table(doc_id), [{'name': name, 'color': '#111111'}])
		opened = self.client.get(f'/api/doc/{doc_id}').get_data(as_text=True)
		self.assertEqual(opened.count('</script>'), 1)

	def test_rename_keeps_the_table(self):
		doc_id = self.create('A')
		self.client.post(f'/api/rename/{doc_id}?to=B')
		self.assertEqual(self.table(doc_id), [{'name': 'ALICE', 'color': '#b3261e'}])

	def test_exports_use_the_documents_own_colors(self):
		doc_id = self.create('A', bookdoc.senders_script([{'name': 'ALICE', 'color': '#00ff00'}]) + SAMPLE.split('\n', 1)[1])
		page = self.client.post(f'/api/export/{doc_id}?format=html').get_data(as_text=True)
		self.assertIn('body div.message[data-from="alice"] { --sender: #00ff00;', page)
		rtf = self.client.post(f'/api/export/{doc_id}?format=rtf').get_data(as_text=True)
		self.assertIn('\\red0\\green255\\blue0', rtf)


class Migration(ServerTest):
	"""A folder from before documents had folders: .html files side by side, sharing images/ and senders.json."""

	EMAIL = '<div class="email" data-from="alice">\n<div class="email-from">Alice</div>\n<div class="email-to">BOB</div>\n<p>Hi.</p>\n</div>\n'

	def setUp(self):
		super().setUp()
		(self.folder / 'images' / 'unused.png').write_bytes(png(3, 3))
		(self.folder / 'senders.json').write_text(
			'[{"name": "ALICE", "color": "#b3261e"}, {"name": "Carol", "color": "#123456"}]', encoding='utf-8')
		(self.folder / 'Old One.html').write_text(
			'<html><body>\n<h1>One</h1>\n<figure><img src="images/wide.png"><figcaption></figcaption></figure>\n'
			+ self.EMAIL + '</body></html>\n', encoding='utf-8')
		# saved by the version that kept the table in the <head>
		(self.folder / 'Old Two.html').write_text(
			'<html><head>' + bookdoc.senders_script([{'name': 'ALICE', 'color': '#00ff00'}]) + '</head><body>\n'
			+ self.EMAIL + '</body></html>\n', encoding='utf-8')
		with contextlib.redirect_stdout(io.StringIO()) as self.said:
			app.migrate_flat_folder()
		self.documents = {document['name']: document['id'] for document in documents.list_documents(self.folder)}

	def test_each_file_becomes_a_document_named_after_it(self):
		self.assertEqual(sorted(self.documents), ['Old One', 'Old Two'])
		one = self.documents['Old One']
		self.assertEqual(bookdoc.parse_xml(self.file(one), strict=True)[0], {'type': 'chapter', 'runs': [('One', frozenset())]})
		self.assertIn('Old One.html', self.said.getvalue())

	def test_each_document_gets_its_pictures_and_colors(self):
		one, two = self.documents['Old One'], self.documents['Old Two']
		self.assertEqual(os.listdir(self.folder / one / 'images'), ['wide.png'])  # only the pictures it uses
		self.assertEqual(os.listdir(self.folder / two / 'images'), [])
		self.assertEqual(self.file(one, 'senders.txt'), '#b3261e  ALICE\n')  # from senders.json, only the senders it uses
		self.assertEqual(self.file(two, 'senders.txt'), '#00ff00  ALICE\n')  # its own table

	def test_nothing_is_deleted(self):
		backup = self.folder / app.BACKUP
		self.assertEqual(sorted(os.listdir(backup)), ['Old One.html', 'Old Two.html', 'images', 'senders.json'])
		self.assertEqual(sorted(os.listdir(backup / 'images')), ['tall.png', 'unused.png', 'wide.png'])
		self.assertEqual(sorted(self.folder.glob('*.html')), [])

	def test_only_done_once_and_names_kept_apart(self):
		(self.folder / 'old one.html').write_text('<p>Another.</p>\n', encoding='utf-8')
		with contextlib.redirect_stdout(io.StringIO()):
			app.migrate_flat_folder()
		names = [document['name'] for document in documents.list_documents(self.folder)]  # (listed by name, capitals aside)
		self.assertEqual(names, ['Old One', 'old one (2)', 'Old Two'])
		self.assertTrue((self.folder / f'{app.BACKUP} (2)' / 'old one.html').exists())


class HtmlDocuments(ServerTest):
	"""Documents saved as HTML, before XML (document.html): read as they are, and saved as XML."""

	def setUp(self):
		super().setUp()
		self.doc_id = self.create('Sample')
		self.blocks = bookdoc.parse_html(SAMPLE)
		self.as_html(self.doc_id, self.blocks)

	def as_html(self, doc_id, blocks):
		"""Make the document as it was saved before XML."""
		folder = self.folder / doc_id
		(folder / 'document.xml').unlink()
		html = bookdoc.document_html(blocks, 'Sample', base_dir=folder, senders=[{'name': 'ALICE', 'color': '#b3261e'}])
		(folder / 'document.html').write_text(html, encoding='utf-8')
		return html

	def convert(self):
		with contextlib.redirect_stdout(io.StringIO()) as said:
			app.convert_html_documents()
		return said.getvalue()

	def test_opened_as_it_is(self):
		self.assertEqual(documents.list_documents(self.folder), [{'id': self.doc_id, 'name': 'Sample'}])
		opened = self.client.get(f'/api/doc/{self.doc_id}').get_data(as_text=True)
		self.assertEqual(bookdoc.parse_document(opened), bookdoc.parse_document(SAMPLE))

	def test_converted_when_the_editor_starts_keeping_the_html(self):
		html = self.file(self.doc_id, 'document.html')
		self.assertIn('Saved 1 document(s) as XML', self.convert())
		self.assertEqual(sorted(p.name for p in (self.folder / self.doc_id).glob('document.*')), ['document.xml'])
		self.assertEqual(self.file(self.doc_id), SAMPLE_XML)
		kept = self.folder / app.XML_BACKUP / self.doc_id / 'document.html'
		self.assertEqual(kept.read_text(encoding='utf-8'), html)
		self.assertEqual(self.convert(), '')  # only once

	def test_one_that_wont_convert_is_left_and_still_opens(self):
		odd = self.as_html(self.create('Odd', '<p>x</p>'), [])
		odd_id = documents.find_by_name(self.folder, 'Odd')
		(self.folder / odd_id / 'document.html').write_text(odd.replace('<p></p>', '<p>Kept.</p><table></table>'), encoding='utf-8')
		said = self.convert()
		self.assertIn(f'{odd_id}/document.html: left as HTML', said)
		self.assertIn('<table>', said)
		self.assertFalse((self.folder / odd_id / 'document.xml').exists())
		opened = self.client.get(f'/api/doc/{odd_id}').get_data(as_text=True)
		self.assertIn('<p>Kept.</p>', opened)  # as it always was opened, passing over what it can't hold

	def test_saving_one_makes_it_xml(self):
		self.save(self.doc_id, '<p>Saved.</p>')
		self.assertEqual(sorted(p.name for p in (self.folder / self.doc_id).glob('document.*')), ['document.xml'])
		self.assertIn('<p>Saved.</p>', self.file(self.doc_id))

	def test_chapter_html_from_before_that(self):
		folder = self.folder / self.doc_id
		(folder / 'document.html').rename(folder / 'chapter.html')
		app.rename_old_files()
		self.convert()
		self.assertEqual(sorted(p.name for p in folder.glob('*.*ml')), ['document.xml'])


class Import(ServerTest):
	def test_rtf_import(self):
		rtf_parser_or_skip(self)
		rtf = bookdoc.html_to_rtf('<h1>Imported</h1>\n<p>Some text.</p>', base_dir=self.folder)
		doc_id = self.new_id()
		result = self.client.post(f'/api/import?doc={doc_id}&name=document.rtf', data=rtf.encode('ascii')).get_json()
		self.assertEqual(result['html'], '<h1>Imported</h1>\n<p>Some text.</p>\n')
		self.assertIn('2 paragraphs', result['report']['summary'])
		self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ['images'])  # nothing saved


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
			doc_id = self.create('Sample')
			self.assertEqual(self.save(doc_id).status_code, 200)
		self.assertIn('book.css', said.getvalue())
		self.assertTrue((self.folder / doc_id / 'document.xml').exists())
		self.assertFalse((self.folder / 'book.css').exists())
		self.assertEqual(self.leftovers(), [])

	def test_book_css_written_on_the_next_save(self):
		lock, _ = self.locked('book.css')
		with lock, contextlib.redirect_stdout(io.StringIO()):
			doc_id = self.create('Sample')
		self.save(doc_id)
		self.assertTrue((self.folder / 'book.css').exists())


if __name__ == '__main__':
	unittest.main()
