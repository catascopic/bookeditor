"""Saved versions: the documents folder as a Git repository, a commit per version of one chapter."""
import subprocess
import unittest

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

	def version(self, chapter_id, message=''):
		response = self.client.post(f'/api/version/{chapter_id}', json={'message': message})
		self.assertEqual(response.status_code, 200)
		return response.get_json()

	def listed(self, chapter_id):
		return self.client.get(f'/api/versions/{chapter_id}').get_json()['versions']

	def test_a_version_is_a_commit_of_that_chapter_only(self):
		saved = self.version(self.a, 'First draft')
		self.assertFalse(saved['unchanged'])
		self.assertEqual(saved['version']['message'], 'First draft')
		self.assertEqual(sorted(git(self.folder, 'ls-files').split()), [
			'.gitignore', f'{self.a}/chapter.html', f'{self.a}/images/tall.png', f'{self.a}/images/wide.png',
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

	def test_other_chapters_changes_stay_out(self):
		self.version(self.a)
		self.version(self.b)
		self.save(self.b, '<p>Changed, not kept.</p>')
		self.save(self.a, '<p>Changed and kept.</p>')
		self.version(self.a)
		self.assertIn('Other.', git(self.folder, 'show', f'HEAD:{self.b}/chapter.html'))
		self.assertIn(f'{self.b}/chapter.html', git(self.folder, 'status', '--porcelain'))  # still to be kept, by B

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
		with self.client.get(f'/chapter/{self.a}/version/{first["id"]}/images/wide.png') as response:
			self.assertEqual(response.status_code, 200)
			self.assertEqual(response.mimetype, 'image/png')
		self.assertEqual(self.client.get(f'/chapter/{self.a}/version/{first["id"]}/images/none.png').status_code, 404)

	def test_no_such_version(self):
		first = self.version(self.a)['version']
		for chapter_id, commit in ((self.b, first['id']), (self.a, '0' * 40), (self.a, 'HEAD'), (self.a, 'abc')):
			with self.subTest(chapter_id=chapter_id, commit=commit):
				self.assertEqual(self.client.get(f'/api/version/{chapter_id}/{commit}').status_code, 404)
				self.assertEqual(self.client.post(f'/api/restore/{chapter_id}/{commit}').status_code, 404)
		self.assertEqual(self.client.get(f'/chapter/{self.a}/version/{first["id"]}/images/..%2Fname.txt').status_code, 404)

	def test_restoring_keeps_the_text_it_replaces(self):
		self.save(self.a, bookdoc.senders_script([{'name': 'ALICE', 'color': '#b3261e'}]) + '<p>One.</p>')
		first = self.version(self.a, 'One')['version']
		self.client.post(f'/api/rename/{self.a}?to=Renamed')
		self.save(self.a, bookdoc.senders_script([{'name': 'Bob', 'color': '#123456'}]) + '<p>Not kept as a version.</p>')
		result = self.client.post(f'/api/restore/{self.a}/{first["id"]}').get_json()
		self.assertIn('One.', self.file(self.a))
		self.assertEqual(self.file(self.a, 'senders.txt'), '#b3261e  ALICE\n')
		self.assertEqual(self.file(self.a, 'name.txt'), 'Renamed\n')  # the name it has now
		self.assertIn('<title>Renamed</title>', self.file(self.a))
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

	def test_unknown_chapter(self):
		self.assertEqual(self.client.post('/api/version/0123abcd', json={}).status_code, 404)
		self.assertEqual(self.client.get('/api/versions/0123abcd').status_code, 404)


if __name__ == '__main__':
	unittest.main()
