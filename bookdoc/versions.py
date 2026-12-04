"""Versions of the documents: the documents folder is a Git repository of its own.

Each document keeps its own history. A version is a commit of one document's folder only (its
document.xml, name.txt, senders.txt and pictures), made when the user saves a version, with
their note as its message. A document's history is the commits that touch its folder, and since
the folder is named by the document's ID, renaming the document never breaks it.

Git does the work; this runs it (it must be installed, as `git`, for there to be versions). The
repository is made the first time it is needed. Its .gitignore leaves out what isn't the
documents' own: book.css (written by the editor), exports, the backup of the old layout.
"""
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from .documents import DOCUMENT_FILE, HTML_DOCUMENT_FILE, NAME_FILE, OLD_DOCUMENT_FILE, is_id

GITIGNORE = '''\
# Written by the book editor. Its versions are of the documents: one folder each.
book.css
*.tmp
# exports
*.docx
*.rtf
*.pdf
# the files as they were before documents had folders
/Before document folders*/
/Before chapter folders*/
# the documents as they were saved before XML
/Before XML*/
'''

# who a version is by when Git hasn't been told (git config user.name / user.email)
FALLBACK_AUTHOR = ('Book editor', 'bookeditor@localhost')

_lock = threading.Lock()  # one Git command at a time: the server answers requests in threads


class VersionsUnavailable(RuntimeError):
	"""Git isn't installed, or the repository can't be used."""


def git_installed() -> bool:
	return shutil.which('git') is not None


def _git(root, *args, check=True) -> subprocess.CompletedProcess:
	try:
		result = subprocess.run(
			['git', *args], cwd=root, capture_output=True, text=True, encoding='utf-8',
			creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
	except FileNotFoundError:
		raise VersionsUnavailable('Git is not installed, so versions cannot be saved. Install it from git-scm.com.') from None
	if check and result.returncode:
		raise VersionsUnavailable(f'git {args[0]} failed: {(result.stderr or result.stdout).strip()}')
	return result


def ensure_repository(root) -> bool:
	"""Make the folder a Git repository of its own if it isn't one yet. True if one was made.

	"Of its own" matters: the folder may be inside another repository (the editor's, say), and
	Git would happily use that one, so this looks for root/.git rather than asking Git."""
	root = Path(root)
	if (root / '.git').exists():
		return False
	with _lock:
		_git(root, 'init', '--quiet')
		# the files as written, byte for byte, whatever this computer's settings
		_git(root, 'config', 'core.autocrlf', 'false')
		if not (root / '.gitignore').exists():
			(root / '.gitignore').write_text(GITIGNORE, encoding='utf-8', newline='\n')
		_git(root, 'add', '--', '.gitignore')
		_git(root, *_author_options(root), 'commit', '--quiet', '-m', 'Start keeping versions of the documents', '--', '.gitignore')
	return True


def _author_options(root) -> list:
	options = []
	for key, fallback in zip(('user.name', 'user.email'), FALLBACK_AUTHOR):
		if not _git(root, 'config', key, check=False).stdout.strip():
			options += ['-c', f'{key}={fallback}']
	return options


def save_version(root, doc_id, message) -> dict | None:
	"""Commit the document's folder as it is on disk now, and nothing else. The new version
	({'id', 'date', 'message'}), or None if nothing has changed since the last one."""
	if not is_id(doc_id):
		raise ValueError(f'not a document ID: {doc_id!r}')
	ensure_repository(root)
	message = ' '.join(message.split()) or 'Saved version'
	with _lock:
		_git(root, 'add', '--all', '--', doc_id)
		if not _git(root, 'status', '--porcelain', '--', doc_id).stdout.strip():
			return None
		# with the folder named, only its changes go in, whatever else is staged
		_git(root, *_author_options(root), 'commit', '--quiet', '-m', message, '--', doc_id)
	return versions(root, doc_id, limit=1)[0]


_FIELD, _RECORD = '\x1f', '\x1e'


def versions(root, doc_id, limit=None) -> list[dict]:
	"""The document's versions, newest first: [{'id': commit hash, 'date': ISO 8601, 'message'}]."""
	if not is_id(doc_id):
		raise ValueError(f'not a document ID: {doc_id!r}')
	if not (Path(root) / '.git').exists():
		return []
	args = ['log', f'--format=%H{_FIELD}%aI{_FIELD}%s{_RECORD}']
	if limit:
		args.append(f'-{limit}')
	with _lock:
		result = _git(root, *args, '--', doc_id, check=False)
	if result.returncode:  # a repository with no commits yet
		return []
	records = [record.strip('\n') for record in result.stdout.split(_RECORD)]
	return [dict(zip(('id', 'date', 'message'), record.split(_FIELD))) for record in records if record]


# ---------------------------------------------------------------- one version: reading, restoring

COMMIT_RE = re.compile(r'^[0-9a-f]{40}$')


class NoSuchVersion(LookupError):
	"""That commit isn't one of the document's versions, or hasn't the file asked for."""


def _check(doc_id, commit):
	if not is_id(doc_id) or not COMMIT_RE.match(commit or ''):
		raise NoSuchVersion(f'{doc_id}@{commit}')


def version_file(root, doc_id, commit, path) -> bytes:
	"""A file of the document's folder (path inside it, as "images/x.png") as it was in that version."""
	_check(doc_id, commit)
	if not (Path(root) / '.git').exists() or '..' in path.split('/'):
		raise NoSuchVersion(path)
	with _lock:
		try:
			result = subprocess.run(
				['git', 'show', f'{commit}:{doc_id}/{path}'], cwd=root, capture_output=True,
				creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
		except FileNotFoundError:
			raise VersionsUnavailable('Git is not installed.') from None
	if result.returncode:
		raise NoSuchVersion(path)
	return result.stdout


DOCUMENT_FILES = (DOCUMENT_FILE, HTML_DOCUMENT_FILE, OLD_DOCUMENT_FILE)  # what a version may hold the document in


def version_document(root, doc_id, commit) -> bytes:
	"""A version's document file: its document.xml, or in a version from before that, its
	document.html (or before that had its name, its chapter.html). See xmlformat.read_document."""
	for name in DOCUMENT_FILES[:-1]:
		try:
			return version_file(root, doc_id, commit, name)
		except NoSuchVersion:
			pass
	return version_file(root, doc_id, commit, OLD_DOCUMENT_FILE)


def restore_files(root, doc_id, commit):
	"""Put the document's text, sender colors and pictures back as they were in that version. Its
	name stays as it is now, and pictures added since stay too (a picture no longer used is
	harmless). Nothing is committed: see app.py, which keeps a version before and after."""
	_check(doc_id, commit)
	with _lock:
		listed = _git(root, 'ls-tree', '-r', '--name-only', commit, '--', f'{doc_id}/', check=False)
		paths = [p for p in listed.stdout.splitlines() if p != f'{doc_id}/{NAME_FILE}']
		if listed.returncode or not {f'{doc_id}/{name}' for name in DOCUMENT_FILES} & set(paths):
			raise NoSuchVersion(f'{doc_id}@{commit}')
		current = Path(root) / doc_id / DOCUMENT_FILE
		if f'{doc_id}/{DOCUMENT_FILE}' not in paths and current.exists():
			# a version from before XML: its document.html is the one to read now (app.py then
			# saves it as document.xml, and the version kept before restoring has this one)
			current.unlink()
		_git(root, 'checkout', commit, '--', *paths)
	old = Path(root) / doc_id / OLD_DOCUMENT_FILE
	if old.exists():  # a version from before document.html had that name: it comes back as it was called next
		os.replace(old, Path(root) / doc_id / HTML_DOCUMENT_FILE)
