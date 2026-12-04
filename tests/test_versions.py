"""Saved versions: the documents folder as a Git repository, a commit per version of one document."""
import contextlib
import io
import subprocess
import unittest

import app
import bookdoc
from tests.test_app import ServerTest

versions = bookdoc.versions


def git(folder, *args) -> str:
	return subprocess.run(['git', *args], cwd=folder, capture_output=True, text=True, check=True).stdout


class Versions(ServerTest):
	def setUp(self):
		if not versions.git_installed():
			self.skipTest('Git is not installed')
		super().setUp()
		self.a = self.create('A', '<p>One.</p>')
		self.b = self.create('B', '<p>Other.</p>')

	def version(self, doc_id, message=''):
		response = self.client.post(f'/api/version/{doc_id}', json={'message': message})
		self.assertEqual(response.status_code, 200)
		return response.get_json()

	def listed(self, doc_id):
		return self.client.get(f'/api/versions/{doc_id}').get_json()['versions']

	def test_a_version_is_a_commit_of_that_document_only(self):
		saved = self.version(self.a, 'First draft')
		self.assertFalse(saved['unchanged'])
		self.assertEqual(saved['version']['message'], 'First draft')
		self.assertEqual(sorted(git(self.folder, 'ls-files').split()), [
			'.gitignore', f'{self.a}/document.xml', f'{self.a}/images/tall.png', f'{self.a}/images/wide.png',
			f'{self.a}/name.txt', f'{self.a}/senders.txt'])
		self.assertEqual(self.listed(self.a), [saved['version']])
		self.assertEqual(self.listed(self.b), [])  # B has no versions: it wasn't part of A's

	def test_the_folder_becomes_a_repository_of_its_own(self):
		self.assertFalse((self.folder / '.git').exists())  # nothing until the first version
		self.version(self.a)
		self.assertTrue((self.folder / '.git').is_dir())
		self.assertIn('book.css', (self.folder / '.gitignore').read_text(encoding='utf-8'))
		self.assertEqual(git(self.folder, 'config', 'core.autocrlf').strip(), 'false')

	def test_inside_another_repository_it_is_still_its_own(self):
		outer = self.folder / 'outer'
		inner = outer / 'documents'
		inner.mkdir(parents=True)
		git(outer, 'init', '--quiet')
		self.assertTrue(versions.ensure_repository(inner))
		self.assertEqual(git(inner, 'rev-parse', '--show-toplevel').strip().lower(), str(inner.resolve()).replace('\\', '/').lower())

	def test_nothing_changed_means_no_new_version(self):
		self.version(self.a, 'One')
		self.assertEqual(self.version(self.a, 'Again'), {'version': None, 'unchanged': True})
		self.assertEqual(len(self.listed(self.a)), 1)

	def test_versions_newest_first_with_dates_and_notes(self):
		self.version(self.a, '  First   draft ')
		self.save(self.a, '<p>Two.</p>')
		self.version(self.a)
		listed = self.listed(self.a)
		self.assertEqual([v['message'] for v in listed], ['Saved version', 'First draft'])  # no note: a plain one
		self.assertRegex(listed[0]['date'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d')
		self.assertRegex(listed[0]['id'], r'^[0-9a-f]{40}$')

	def test_renaming_keeps_the_history(self):
		self.version(self.a, 'Before')
		self.client.post(f'/api/rename/{self.a}?to=Renamed')
		self.version(self.a, 'After')
		self.assertEqual([v['message'] for v in self.listed(self.a)], ['After', 'Before'])
		self.assertEqual(git(self.folder, 'show', f'HEAD:{self.a}/name.txt'), 'Renamed\n')

	def test_other_documents_changes_stay_out(self):
		self.version(self.a)
		self.version(self.b)
		self.save(self.b, '<p>Changed, not kept.</p>')
		self.save(self.a, '<p>Changed and kept.</p>')
		self.version(self.a)
		self.assertIn('Other.', git(self.folder, 'show', f'HEAD:{self.b}/document.xml'))
		self.assertIn(f'{self.b}/document.xml', git(self.folder, 'status', '--porcelain'))  # still to be kept, by B

	def test_reading_a_version(self):
		self.save(self.a, bookdoc.senders_script([{'name': 'ALICE', 'color': '#b3261e'}]) + '<p>One.</p>')
		first = self.version(self.a, 'One')['version']
		self.save(self.a, bookdoc.senders_script([{'name': 'Bob', 'color': '#123456'}]) + '<p>Two.</p>')
		self.version(self.a, 'Two')
		old = self.client.get(f'/api/version/{self.a}/{first["id"]}').get_data(as_text=True)
		self.assertEqual(bookdoc.parse_document(old), (
			[{'type': 'body', 'runs': [('One.', frozenset())]}], [{'name': 'ALICE', 'color': '#b3261e'}]))  # its colors too

	def test_a_versions_pictures_even_once_gone(self):
		first = self.version(self.a)['version']
		(self.folder / self.a / 'images' / 'wide.png').unlink()
		with self.client.get(f'/doc/{self.a}/version/{first["id"]}/images/wide.png') as response:
			self.assertEqual(response.status_code, 200)
			self.assertEqual(response.mimetype, 'image/png')
		self.assertEqual(self.client.get(f'/doc/{self.a}/version/{first["id"]}/images/none.png').status_code, 404)

	def test_no_such_version(self):
		first = self.version(self.a)['version']
		for doc_id, commit in ((self.b, first['id']), (self.a, '0' * 40), (self.a, 'HEAD'), (self.a, 'abc')):
			with self.subTest(doc_id=doc_id, commit=commit):
				self.assertEqual(self.client.get(f'/api/version/{doc_id}/{commit}').status_code, 404)
				self.assertEqual(self.client.post(f'/api/restore/{doc_id}/{commit}').status_code, 404)
		self.assertEqual(self.client.get(f'/doc/{self.a}/version/{first["id"]}/images/..%2Fname.txt').status_code, 404)

	def test_restoring_keeps_the_text_it_replaces(self):
		self.save(self.a, bookdoc.senders_script([{'name': 'ALICE', 'color': '#b3261e'}]) + '<p>One.</p>')
		first = self.version(self.a, 'One')['version']
		self.client.post(f'/api/rename/{self.a}?to=Renamed')
		self.save(self.a, bookdoc.senders_script([{'name': 'Bob', 'color': '#123456'}]) + '<p>Not kept as a version.</p>')
		result = self.client.post(f'/api/restore/{self.a}/{first["id"]}').get_json()
		self.assertIn('One.', self.file(self.a))
		self.assertEqual(self.file(self.a, 'senders.txt'), '#b3261e  ALICE\n')
		self.assertEqual(self.file(self.a, 'name.txt'), 'Renamed\n')  # the name it has now
		messages = [v['message'] for v in self.listed(self.a)]
		self.assertEqual(messages[1:], ['Before restoring an earlier version', 'One'])
		self.assertRegex(messages[0], r'^Restored the version of [A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d\d [AP]M: One$')
		self.assertEqual(result['restored']['message'], messages[0])
		before = self.client.get(f'/api/version/{self.a}/{result["kept"]["id"]}').get_data(as_text=True)
		self.assertIn('Not kept as a version.', before)  # so restoring can be undone, by restoring that
		self.assertEqual(git(self.folder, 'status', '--porcelain', '--', self.a), '')

	def test_restoring_brings_back_pictures_and_keeps_new_ones(self):
		first = self.version(self.a)['version']
		(self.folder / self.a / 'images' / 'wide.png').unlink()
		(self.folder / self.a / 'images' / 'new.png').write_bytes(b'not used')
		self.client.post(f'/api/restore/{self.a}/{first["id"]}')
		self.assertEqual(sorted(p.name for p in (self.folder / self.a / 'images').iterdir()), ['new.png', 'tall.png', 'wide.png'])

	def old_version(self, name, text):
		"""A version of A from before XML: its folder held name (document.html, or before that
		chapter.html), the HTML of text. Then the editor starts, saving A as XML again."""
		folder = self.folder / self.a
		self.version(self.a)  # (to start the repository)
		(folder / 'document.xml').unlink()
		(folder / name).write_text(bookdoc.document_html(bookdoc.parse_html(text), 'A'), encoding='utf-8')
		git(self.folder, 'add', '--all', '--', self.a)
		git(self.folder, 'commit', '--quiet', '-m', 'Before XML', '--', self.a)
		with contextlib.redirect_stdout(io.StringIO()):
			app.rename_old_files()
			app.convert_html_documents()
		old = self.listed(self.a)[0]
		self.assertEqual(self.documents(), ['document.xml'])
		self.save(self.a, '<p>Newer.</p>')
		return old

	def documents(self):
		return sorted(p.name for p in (self.folder / self.a).glob('*.*ml'))

	def test_versions_from_before_xml(self):
		old = self.old_version('document.html', '<p>Was <em>HTML</em>.</p>')
		self.assertIn('Was <em>HTML</em>.', self.client.get(f'/api/version/{self.a}/{old["id"]}').get_data(as_text=True))
		compared = self.client.get(f'/api/compare/{self.a}?from={old["id"]}&to=now').get_json()
		self.assertEqual([row['kind'] for row in compared['rows']], ['removed', 'added'])
		as_xml = self.client.get(f'/api/compare/{self.a}?from={old["id"]}&to=now&as=xml').get_json()
		(row,) = as_xml['rows']
		old_line = ''.join(part['text'] for part in row['parts'] if part['op'] != 'ins')
		self.assertEqual(old_line, '<p>Was <i>HTML</i>.</p>')  # the old one as the XML it would be now
		self.assertEqual(self.client.post(f'/api/restore/{self.a}/{old["id"]}').status_code, 200)
		self.assertEqual(self.documents(), ['document.xml'])  # restored, and saved as XML
		self.assertIn('Was <i>HTML</i>.', self.file(self.a))
		self.assertEqual(git(self.folder, 'ls-files', '--', f'{self.a}/*.*ml').split(), [f'{self.a}/document.xml'])
		self.assertEqual(git(self.folder, 'status', '--porcelain', '--', self.a), '')

	def test_versions_from_when_the_file_was_chapter_html(self):
		old = self.old_version('chapter.html', '<p>One.</p>')
		self.assertIn('One.', self.client.get(f'/api/version/{self.a}/{old["id"]}').get_data(as_text=True))
		self.assertEqual(self.client.post(f'/api/restore/{self.a}/{old["id"]}').status_code, 200)
		self.assertEqual(self.documents(), ['document.xml'])
		self.assertIn('<p>One.</p>', self.file(self.a))
		self.assertEqual(git(self.folder, 'ls-files', '--', f'{self.a}/*.*ml').split(), [f'{self.a}/document.xml'])

	def test_unknown_document(self):
		self.assertEqual(self.client.post('/api/version/0123abcd', json={}).status_code, 404)
		self.assertEqual(self.client.get('/api/versions/0123abcd').status_code, 404)


if __name__ == '__main__':
	unittest.main()
