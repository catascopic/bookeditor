"""Book editor: a small local web app.

	python app.py [folder-with-your-chapters] [--port N]

then open http://127.0.0.1:8765 in a browser.  The server restarts itself when a .py file
changes, and on Ctrl+C (press it twice to quit).  The folder (default: documents) holds a
folder per chapter (see bookdoc/chapters.py); an older folder of chapter files side by side is
moved into that form when the editor starts.  The File menu prints (or saves a PDF), and exports a page that stands
alone (.html), a .docx for Google Docs, or RTF, each saved wherever you choose.
"""
import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_from_directory
from werkzeug.serving import make_server

import bookdoc
import rtfimport

HERE = Path(__file__).parent
STATIC = HERE / 'static'
VENDOR = HERE / 'vendor'
HOST = '127.0.0.1'
PORT = 8765
RESTART_DELAY = 1  # seconds between Ctrl+C and the restart
WATCH_INTERVAL = 0.5  # seconds between checks for changed code
WATCH_SKIP = {'vendor', 'documents', 'static', 'tests', '__pycache__'}
CHILD_ENV = 'BOOKEDITOR_SERVER'  # set in the process that actually serves
BACKUP = 'Before chapter folders'  # where migrate_flat_folder puts the old files
REPLACE_TRIES, REPLACE_WAIT = 10, 0.05  # write_atomic: tries at replacing a file, seconds between

app = Flask(__name__, static_folder=None)
docs_dir = HERE / 'documents'


chapters = bookdoc.chapters
CHAPTER, NAME, SENDERS = chapters.CHAPTER_FILE, chapters.NAME_FILE, chapters.SENDERS_TEXT


def chapter_dir(chapter_id: str) -> Path:
	"""The folder of the chapter with that ID, which needn't exist yet."""
	if not chapters.is_id(chapter_id):
		abort(400, 'bad chapter ID')
	return docs_dir / chapter_id


def saved_chapter(chapter_id: str) -> Path:
	"""The folder of a chapter that has been saved."""
	folder = chapter_dir(chapter_id)
	if not (folder / CHAPTER).is_file():
		abort(404)
	return folder


def chapter_name(raw) -> str:
	name = ' '.join((raw or '').split())
	if not name or name.startswith('.') or not chapters.NAME_RE.match(name):
		abort(400, 'bad chapter name')
	return name


def chapter_text(folder: Path) -> str:
	"""A saved chapter as the editor is given it: its sender table, then its blocks."""
	return bookdoc.editor_text((folder / CHAPTER).read_text(encoding='utf-8'), chapters.read_senders(folder))


def write_chapter(folder: Path, text: str, name: str):
	"""Save a chapter from text as the editor sends it (its sender table, then its blocks), as
	senders.txt and chapter.html. Both are worked out before either is written, so text that
	can't be read (UnknownContent) changes nothing. Text with no table keeps the colors there are."""
	blocks, senders = bookdoc.parse_document(text, strict=True)
	if senders is None:
		senders = chapters.read_senders(folder)
	html = bookdoc.document_html(blocks, name, base_dir=folder, senders=senders)
	folder.mkdir(exist_ok=True)
	write_atomic(folder / SENDERS, chapters.senders_text(senders))
	write_atomic(folder / CHAPTER, html)


def write_atomic(path: Path, text: str, encoding='utf-8'):
	"""Write a file whole or not at all: into a temporary file beside it, then over it.

	On Windows the last step fails while another program briefly has the file open (a virus
	scanner, a browser showing it), so it is tried a few times. If it still fails, the
	temporary file is removed and the error raised.
	"""
	fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
	try:
		with os.fdopen(fd, 'w', encoding=encoding, newline='\n') as f:
			f.write(text)
		for attempt in range(REPLACE_TRIES):
			try:
				os.replace(tmp, path)
				return
			except PermissionError:
				if attempt == REPLACE_TRIES - 1:
					raise
				time.sleep(REPLACE_WAIT)
	except BaseException:
		try:
			os.unlink(tmp)
		except OSError:
			pass
		raise


def sync_book_css():
	"""Keep the documents folder's book.css in step with styles.json.

	It is only for reading the chapters outside the editor, so failing to write it never
	fails a save: it is tried again on the next one.
	"""
	path = docs_dir / bookdoc.BOOK_CSS
	css = bookdoc.book_css()
	try:
		if path.read_text(encoding='utf-8') == css:
			return
	except OSError:
		pass
	try:
		write_atomic(path, css)
	except OSError as error:
		print(f'Could not update {path} ({error}); it will be tried again on the next save.', flush=True)


@app.get('/')
def index():
	page = (STATIC / 'index.html').read_text(encoding='utf-8')
	import_map = (VENDOR / 'importmap.json').read_text(encoding='utf-8')
	return page.replace('/*IMPORTMAP*/', import_map)


@app.get('/styles.css')
def styles_css():
	# generated on every request, so editing styles.json only needs a page refresh
	return Response(bookdoc.to_css(), mimetype='text/css')


@app.get('/static/<path:name>')
def static_file(name):
	return send_from_directory(STATIC, name)


@app.get('/npm/<path:name>')
def vendor_module(name):
	return send_from_directory(VENDOR / 'npm', name, mimetype='text/javascript')


@app.get('/fonts/<path:name>')
def vendor_font(name):
	return send_from_directory(VENDOR / 'fonts', name)


@app.get('/api/files')
def list_files():
	return jsonify(folder=str(docs_dir), chapters=chapters.list_chapters(docs_dir))


@app.post('/api/new')
def new_chapter():
	"""An ID for a new chapter. Nothing is written until it is saved (or given a picture)."""
	return jsonify(id=chapters.new_id(docs_dir))


@app.get('/api/doc/<chapter_id>')
def read_doc(chapter_id):
	# the editor only ever sees the sender table and the blocks; the rest is ours to write
	return Response(chapter_text(saved_chapter(chapter_id)), mimetype='text/plain')


@app.get('/api/doc/<chapter_id>/senders')
def read_doc_senders(chapter_id):
	"""One chapter's table of email colors, for importing them into another."""
	return jsonify(senders=chapters.read_senders(saved_chapter(chapter_id)))


@app.errorhandler(bookdoc.UnknownContent)
def unknown_content(error):
	# a document holding something the file format can't: not written, rather than have it lost
	return jsonify(error=str(error)), 400


@app.put('/api/doc/<chapter_id>')
def save_doc(chapter_id):
	"""Save a chapter. A new one (?new=1&name=…) must have an ID and a name no chapter has yet."""
	folder = chapter_dir(chapter_id)
	text = request.get_data(as_text=True)
	if request.args.get('new'):
		name = chapter_name(request.args.get('name'))
		if (folder / CHAPTER).exists():
			abort(409, 'that chapter already exists')
		if chapters.find_by_name(docs_dir, name):
			abort(409, 'a chapter with that name already exists')
		write_chapter(folder, text, name)
		write_atomic(folder / NAME, name + '\n')
	else:
		folder = saved_chapter(chapter_id)
		write_chapter(folder, text, chapters.read_name(folder))
	sync_book_css()
	return jsonify(saved=str(folder / CHAPTER))


@app.post('/api/rename/<chapter_id>')
def rename_doc(chapter_id):
	"""Give a chapter a new name (?to=…). Only name.txt changes, and the <title> it falls back on:
	the chapter stays in its folder, under its ID."""
	folder, name = saved_chapter(chapter_id), chapter_name(request.args.get('to'))
	if chapters.find_by_name(docs_dir, name, but=chapter_id):
		abort(409, 'a chapter with that name already exists')
	write_chapter(folder, chapter_text(folder), name)  # (a file that can't be read is refused before anything changes)
	write_atomic(folder / NAME, name + '\n')
	return jsonify(renamed=name)


@app.errorhandler(bookdoc.versions.VersionsUnavailable)
def versions_unavailable(error):
	return jsonify(error=str(error)), 503


@app.post('/api/version/<chapter_id>')
def save_version(chapter_id):
	"""Save a version of a chapter, as it is on disk: a commit of its folder, with the note
	({"message": ...}) as its message. The editor saves the chapter first."""
	folder = saved_chapter(chapter_id)
	message = str((request.get_json(force=True, silent=True) or {}).get('message') or '')
	version = bookdoc.versions.save_version(docs_dir, folder.name, message)
	return jsonify(version=version, unchanged=version is None)


@app.get('/api/versions/<chapter_id>')
def list_versions(chapter_id):
	"""A chapter's versions, newest first."""
	return jsonify(versions=bookdoc.versions.versions(docs_dir, saved_chapter(chapter_id).name))


@app.errorhandler(bookdoc.versions.NoSuchVersion)
def no_such_version(error):
	return jsonify(error='There is no such version of this chapter.'), 404


@app.get('/api/version/<chapter_id>/<commit>')
def read_version(chapter_id, commit):
	"""A version of a chapter, as the editor is given a chapter (its sender table, then its blocks)."""
	folder = saved_chapter(chapter_id)
	html = bookdoc.versions.version_file(docs_dir, folder.name, commit, CHAPTER).decode('utf-8')
	try:
		senders = chapters.parse_senders(bookdoc.versions.version_file(docs_dir, folder.name, commit, SENDERS).decode('utf-8'))
	except bookdoc.versions.NoSuchVersion:
		senders = []
	return Response(bookdoc.editor_text(html, senders), mimetype='text/plain')


@app.get('/chapter/<chapter_id>/version/<commit>/images/<name>')
def read_version_image(chapter_id, commit, name):
	"""A picture as it was in a version (it may not be in the chapter's folder any more)."""
	if not bookdoc.pictures.IMAGE_SRC_RE.match(f'{chapters.IMAGES}/{name}'):
		abort(404)
	data = bookdoc.versions.version_file(docs_dir, saved_chapter(chapter_id).name, commit, f'{chapters.IMAGES}/{name}')
	info = bookdoc.image_info(data)
	return Response(data, mimetype='image/png' if info and info[0] == 'png' else 'image/jpeg')


@app.get('/api/compare/<chapter_id>')
def compare_versions(chapter_id):
	"""What changed in a chapter between two versions (?from=…&to=…, each a version's commit, or
	"now" for the chapter as it is on disk), word by word: see bookdoc/compare.py."""
	folder = saved_chapter(chapter_id)

	def blocks(which):
		if which == 'now':
			text = (folder / CHAPTER).read_text(encoding='utf-8')
		else:
			text = bookdoc.versions.version_file(docs_dir, folder.name, which, CHAPTER).decode('utf-8')
		return bookdoc.parse_html(bookdoc.body_of(text))

	rows = bookdoc.compare.compare(blocks(request.args.get('from', '')), blocks(request.args.get('to', 'now')))
	return jsonify(rows=rows, summary=bookdoc.compare.summary(rows))


def readable_time(iso: str) -> str:
	"""A version's time as the editor shows it: "Nov 13, 2026, 7:14 PM"."""
	when = datetime.fromisoformat(iso)
	return f"{when:%b} {when.day}, {when.year}, {when.hour % 12 or 12}:{when:%M} {'AM' if when.hour < 12 else 'PM'}"


@app.post('/api/restore/<chapter_id>/<commit>')
def restore_version(chapter_id, commit):
	"""Make an earlier version the chapter's text again. The text as it was is kept as a version
	first (if it isn't one already), and the restored text is kept as a new version after, so
	restoring loses nothing and can itself be undone by restoring."""
	folder = saved_chapter(chapter_id)
	listed = {version['id']: version for version in bookdoc.versions.versions(docs_dir, folder.name)}
	if commit not in listed:
		raise bookdoc.versions.NoSuchVersion(commit)
	old = listed[commit]
	kept = bookdoc.versions.save_version(docs_dir, folder.name, 'Before restoring an earlier version')
	bookdoc.versions.restore_files(docs_dir, folder.name, commit)
	write_chapter(folder, chapter_text(folder), chapters.read_name(folder))  # its title and color rules as they are now
	when = readable_time(old['date'])
	note = '' if old['message'] == 'Saved version' else f': {old["message"]}'
	restored = bookdoc.versions.save_version(docs_dir, folder.name, f'Restored the version of {when}{note}')
	return jsonify(restored=restored, kept=kept)


@app.get('/documents/<path:name>')
def read_document_file(name):
	# the folder exactly as it is on disk: a saved chapter here looks as it would opened from Explorer
	return send_from_directory(docs_dir, name)


@app.get('/chapter/<chapter_id>/images/<path:name>')
def read_image(chapter_id, name):
	# a chapter refers to its pictures as "images/<file>", relative to its own folder
	return send_from_directory(chapter_dir(chapter_id) / chapters.IMAGES, name)


@app.post('/api/image')
def save_image():
	"""Store an uploaded picture in its chapter's images folder (?chapter=ID) and say what to call it."""
	folder = chapter_dir(request.args.get('chapter') or '')
	data = request.get_data()
	if not bookdoc.image_info(data):
		abort(415, 'only PNG and JPEG pictures can be used')
	name = bookdoc.store_image(folder / chapters.IMAGES, Path(request.args.get('name') or 'picture').stem, data)
	return jsonify(src=f'{chapters.IMAGES}/{name}')


@app.post('/api/import')
def import_rtf():
	"""Turn an uploaded RTF file into the editor's blocks, with a report. Saves only its pictures,
	into the folder of the chapter it is to become (?chapter=ID)."""
	folder = chapter_dir(request.args.get('chapter') or '')
	stem = Path(request.args.get('name') or 'imported').stem
	handle, temp = tempfile.mkstemp(suffix='.rtf')
	try:
		with os.fdopen(handle, 'wb') as f:
			f.write(request.get_data())
		blocks, report = rtfimport.import_rtf(
			temp, store_picture=lambda data, kind: f'{chapters.IMAGES}/' + bookdoc.store_image(folder / chapters.IMAGES, stem, data))
	except ImportError as error:
		return jsonify(error=str(error)), 500
	except Exception as error:
		return jsonify(error=f'the file could not be read as RTF ({type(error).__name__}: {error})'), 400
	finally:
		os.unlink(temp)
	return jsonify(html=bookdoc.blocks_to_html(blocks), report=report.to_dict())


# ?format= for /api/export: (media type, chapter folder and name -> the file's bytes). The
# editor's Save dialog names the same formats and types (EXPORTS in static/editor/documents.js).
EXPORTS = {
	'html': ('text/html', lambda folder, name: bookdoc.printable_html(
		(folder / CHAPTER).read_text(encoding='utf-8'), folder, fallback_title=name, senders=chapters.read_senders(folder)).encode('utf-8')),
	'docx': (bookdoc.DOCX_TYPE, lambda folder, name: bookdoc.html_to_docx(chapter_text(folder), base_dir=folder)),
	'rtf': ('application/rtf', lambda folder, name: bookdoc.html_to_rtf(chapter_text(folder), base_dir=folder).encode('ascii')),
}


@app.post('/api/export/<chapter_id>')
def export_doc(chapter_id):
	"""The chapter as a printable page, a .docx or RTF. The editor saves it where the user chooses."""
	folder = saved_chapter(chapter_id)
	if request.args.get('format', 'rtf') not in EXPORTS:
		abort(400, 'unknown format')
	kind, make = EXPORTS[request.args.get('format', 'rtf')]
	return Response(make(folder, chapters.read_name(folder)), mimetype=kind)


@app.get('/print/<chapter_id>')
def print_doc(chapter_id):
	"""The chapter as a page to print or save as PDF; the print dialog opens once it has loaded."""
	folder = saved_chapter(chapter_id)
	html = bookdoc.printable_html(
		(folder / CHAPTER).read_text(encoding='utf-8'), folder, fallback_title=chapters.read_name(folder),
		print_now=True, senders=chapters.read_senders(folder))
	return Response(html, mimetype='text/html')


@app.after_request
def no_cache(response):
	# the documents folder changes as you work (chapters, book.css), so it is never cached either
	live = ('/api', '/styles.css', '/static', '/chapter', '/documents', '/print')
	response.headers['Cache-Control'] = 'no-store' if request.path.startswith(live) or request.path == '/' else 'max-age=86400'
	return response


def migrate_flat_folder():
	"""Give each chapter of a folder from before chapters had folders (.html files side by side,
	sharing images/ and senders.json) a folder of its own, named by a new ID, holding the file
	as chapter.html, its name (the old file name), the colors of its senders and copies of its
	pictures. Nothing is deleted: the old files are moved into a backup folder, BACKUP."""
	old = sorted(docs_dir.glob('*.html'))
	if not old:
		return
	backup, number = docs_dir / BACKUP, 2
	while backup.exists():
		backup, number = docs_dir / f'{BACKUP} ({number})', number + 1
	taken = {chapter['name'].casefold() for chapter in chapters.list_chapters(docs_dir)}
	for path in old:
		text = path.read_text(encoding='utf-8')
		blocks = bookdoc.parse_html(bookdoc.body_of(text))
		name, number = path.stem, 2
		while name.casefold() in taken:
			name, number = f'{path.stem} ({number})', number + 1
		taken.add(name.casefold())
		folder = docs_dir / chapters.new_id(docs_dir)
		(folder / chapters.IMAGES).mkdir(parents=True)
		for src in chapters.picture_srcs(blocks):
			if bookdoc.pictures.IMAGE_SRC_RE.match(src) and (docs_dir / src).is_file():
				shutil.copy2(docs_dir / src, folder / src)
		senders = bookdoc.senders_of(text, docs_dir)
		write_atomic(folder / SENDERS, chapters.senders_text(senders))
		write_atomic(folder / CHAPTER, bookdoc.document_html(blocks, name, base_dir=folder, senders=senders))
		write_atomic(folder / NAME, name + '\n')
		print(f'{path.name}: now the chapter "{name}", in {folder.name}', flush=True)
	backup.mkdir()
	for path in [*old, docs_dir / bookdoc.SENDERS_FILE, docs_dir / chapters.IMAGES]:
		if path.exists():
			os.replace(path, backup / path.name)
	print(f'The files as they were are in {backup}', flush=True)


def source_snapshot():
	"""Modification times of every .py file in the project, to notice code changes.

	Watching the whole folder is simpler than tracking which modules are imported, and it
	also covers a file that failed to import. Pages, scripts and styles.json are read fresh
	on each request, so they need no restart -- only a browser refresh.
	"""
	snapshot = {}
	for folder, subfolders, files in os.walk(HERE):
		subfolders[:] = [d for d in subfolders if d not in WATCH_SKIP and not d.startswith('.')]
		for name in files:
			if name.endswith('.py'):
				path = os.path.join(folder, name)
				try:
					snapshot[path] = os.stat(path).st_mtime_ns
				except OSError:
					pass  # deleted or mid-save
	return snapshot


def require_free_port(port):
	with socket.socket() as probe:
		try:
			probe.bind((HOST, port))
		except OSError:
			raise SystemExit(
				f'Port {port} is already in use. Is the editor already running? '
				f'Stop that copy, or pick another port with --port.') from None


def supervise(port):
	"""Run the server in a child process, and start a new one when asked to.

	- A .py file changes: restart straight away.
	- Ctrl+C: restart after RESTART_DELAY seconds; a second Ctrl+C in that time exits.
	- The server dies by itself (say, a syntax error in an edit): wait for the next code
	  change and try again.

	The supervisor itself only ever runs this function, so it survives any broken edit.
	"""
	require_free_port(port)
	while True:
		before = source_snapshot()
		child = subprocess.Popen([sys.executable, *sys.argv], env={**os.environ, CHILD_ENV: '1'})
		try:
			while child.poll() is None and source_snapshot() == before:
				time.sleep(WATCH_INTERVAL)
			if child.poll() is None:
				print('\n--- code changed, restarting ---', flush=True)
				child.terminate()
				child.wait()
				continue
			print(f'\n--- server stopped (exit code {child.returncode}); '
				'waiting for a code change to try again, Ctrl+C to restart now ---', flush=True)
			while source_snapshot() == before:
				time.sleep(WATCH_INTERVAL)
		except KeyboardInterrupt:
			try:
				# the child shares this console, so it received the same Ctrl+C
				try:
					child.wait(timeout=5)
				except subprocess.TimeoutExpired:
					child.terminate()
					child.wait()
				print(f'\nRestarting in {RESTART_DELAY:g}s (press Ctrl+C again to exit)', flush=True)
				time.sleep(RESTART_DELAY)
			except KeyboardInterrupt:
				if child.poll() is None:
					child.terminate()
				return


def serve(port):
	if not (VENDOR / 'importmap.json').exists():
		sys.exit('TipTap is not downloaded yet. Run:  python fetch_vendor.py')
	docs_dir.mkdir(parents=True, exist_ok=True)
	migrate_flat_folder()
	sync_book_css()
	print(f'Documents folder: {docs_dir}')
	print(f'Open http://{HOST}:{port}', flush=True)
	try:
		make_server(HOST, port, app, threaded=True).serve_forever()
	except KeyboardInterrupt:
		pass


if __name__ == '__main__':
	parser = argparse.ArgumentParser(description='Book editor server')
	parser.add_argument('folder', nargs='?', help='folder holding your chapters (default: documents)')
	parser.add_argument('-p', '--port', type=int, default=PORT, help=f'server port number (default: {PORT})')
	args = parser.parse_args()
	if os.environ.get(CHILD_ENV):
		if args.folder:
			docs_dir = Path(args.folder).resolve()
		serve(args.port)
	else:
		supervise(args.port)
