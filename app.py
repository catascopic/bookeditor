"""Book editor: a small local web app.

	python app.py [folder-with-your-documents] [--port N]

then open http://127.0.0.1:8765 in a browser.  The server restarts itself when a .py file
changes, and on Ctrl+C (press it twice to quit).  The folder (default: documents) holds a
folder per document (see bookdoc/documents.py), each saved as XML (bookdoc/xmlformat.py); an
older folder of document files side by side, or documents saved as HTML, are moved into that form
when the editor starts.  The File menu prints (or saves a PDF), and exports a page that stands
alone (.html), a .docx for Google Docs, RTF, or Markdown, each saved wherever you choose.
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
BACKUP = 'Before document folders'  # where migrate_flat_folder puts the old files
XML_BACKUP = 'Before XML'  # where convert_html_documents puts the HTML files it replaces
REPLACE_TRIES, REPLACE_WAIT = 10, 0.05  # write_atomic: tries at replacing a file, seconds between

app = Flask(__name__, static_folder=None)
docs_dir = HERE / 'documents'


documents = bookdoc.documents
DOCUMENT, NAME, SENDERS = documents.DOCUMENT_FILE, documents.NAME_FILE, documents.SENDERS_TEXT
HTML_DOCUMENT = documents.HTML_DOCUMENT_FILE


def document_dir(doc_id: str) -> Path:
	"""The folder of the document with that ID, which needn't exist yet."""
	if not documents.is_id(doc_id):
		abort(400, 'bad document ID')
	return docs_dir / doc_id


def saved_document(doc_id: str) -> Path:
	"""The folder of a document that has been saved."""
	folder = document_dir(doc_id)
	if not documents.document_file(folder):
		abort(404)
	return folder


def document_name(raw) -> str:
	name = ' '.join((raw or '').split())
	if not name or name.startswith('.') or not documents.NAME_RE.match(name):
		abort(400, 'bad document name')
	return name


def document_blocks(folder: Path) -> list[dict]:
	"""A saved document's blocks. Its XML is read strictly: a file holding anything the format has
	no place for (edited by hand, say) is refused (UnknownContent), naming it, rather than have
	the next save drop it. A document.html from before XML is read as it always was."""
	path = documents.document_file(folder)
	return bookdoc.read_document(path.read_text(encoding='utf-8'), strict=path.name == DOCUMENT)


def document_text(folder: Path) -> str:
	"""A saved document as the editor is given it: its sender table, then its blocks."""
	return bookdoc.editor_text(document_blocks(folder), documents.read_senders(folder))


def write_document(folder: Path, text: str):
	"""Save a document from text as the editor sends it (its sender table, then its blocks), as
	senders.txt and document.xml. Both are worked out before either is written, so text that
	can't be read (UnknownContent) changes nothing. Text with no table keeps the colors there are.
	A document.html from before XML is removed once document.xml has taken its place."""
	blocks, senders = bookdoc.parse_document(text, strict=True)
	if senders is None:
		senders = documents.read_senders(folder)
	xml = bookdoc.document_xml(blocks)
	folder.mkdir(exist_ok=True)
	write_atomic(folder / SENDERS, documents.senders_text(senders))
	write_atomic(folder / DOCUMENT, xml)
	(folder / HTML_DOCUMENT).unlink(missing_ok=True)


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

	It is only for reading the documents outside the editor, so failing to write it never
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


@app.get('/api/entry-styles')
def entry_styles():
	# the styles a journal entry can take (journal, casebook, ...), read fresh like styles.css
	return jsonify(styles=bookdoc.journal_styles(bookdoc.load_styles()))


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
	return jsonify(folder=str(docs_dir), documents=documents.list_documents(docs_dir))


@app.post('/api/new')
def new_document():
	"""An ID for a new document. Nothing is written until it is saved (or given a picture)."""
	return jsonify(id=documents.new_id(docs_dir))


@app.get('/api/doc/<doc_id>')
def read_doc(doc_id):
	# the editor only ever sees the sender table and the blocks; the rest is ours to write
	return Response(document_text(saved_document(doc_id)), mimetype='text/plain')


@app.get('/api/doc/<doc_id>/senders')
def read_doc_senders(doc_id):
	"""One document's table of message colors, for importing them into another."""
	return jsonify(senders=documents.read_senders(saved_document(doc_id)))


@app.errorhandler(bookdoc.UnknownContent)
def unknown_content(error):
	# a document holding something the file format can't: not written, rather than have it lost
	return jsonify(error=str(error)), 400


@app.put('/api/doc/<doc_id>')
def save_doc(doc_id):
	"""Save a document. A new one (?new=1&name=…) must have an ID and a name no document has yet."""
	folder = document_dir(doc_id)
	text = request.get_data(as_text=True)
	if request.args.get('new'):
		name = document_name(request.args.get('name'))
		if documents.document_file(folder):
			abort(409, 'that document already exists')
		if documents.find_by_name(docs_dir, name):
			abort(409, 'a document with that name already exists')
		write_document(folder, text)
		write_atomic(folder / NAME, name + '\n')
	else:
		folder = saved_document(doc_id)
		write_document(folder, text)
	sync_book_css()
	return jsonify(saved=str(folder / DOCUMENT))


@app.post('/api/rename/<doc_id>')
def rename_doc(doc_id):
	"""Give a document a new name (?to=…). Only name.txt changes: the document stays in its
	folder, under its ID."""
	folder, name = saved_document(doc_id), document_name(request.args.get('to'))
	if documents.find_by_name(docs_dir, name, but=doc_id):
		abort(409, 'a document with that name already exists')
	write_atomic(folder / NAME, name + '\n')
	return jsonify(renamed=name)


@app.errorhandler(bookdoc.versions.VersionsUnavailable)
def versions_unavailable(error):
	return jsonify(error=str(error)), 503


@app.post('/api/version/<doc_id>')
def save_version(doc_id):
	"""Save a version of a document, as it is on disk: a commit of its folder, with the note
	({"message": ...}) as its message. The editor saves the document first."""
	folder = saved_document(doc_id)
	message = str((request.get_json(force=True, silent=True) or {}).get('message') or '')
	version = bookdoc.versions.save_version(docs_dir, folder.name, message)
	return jsonify(version=version, unchanged=version is None)


@app.get('/api/versions/<doc_id>')
def list_versions(doc_id):
	"""A document's versions, newest first."""
	return jsonify(versions=bookdoc.versions.versions(docs_dir, saved_document(doc_id).name))


@app.errorhandler(bookdoc.versions.NoSuchVersion)
def no_such_version(error):
	return jsonify(error='There is no such version of this document.'), 404


@app.get('/api/version/<doc_id>/<commit>')
def read_version(doc_id, commit):
	"""A version of a document, as the editor is given a document (its sender table, then its blocks)."""
	folder = saved_document(doc_id)
	blocks = bookdoc.read_document(bookdoc.versions.version_document(docs_dir, folder.name, commit).decode('utf-8'))
	try:
		senders = documents.parse_senders(bookdoc.versions.version_file(docs_dir, folder.name, commit, SENDERS).decode('utf-8'))
	except bookdoc.versions.NoSuchVersion:
		senders = []
	return Response(bookdoc.editor_text(blocks, senders), mimetype='text/plain')


@app.get('/doc/<doc_id>/version/<commit>/images/<name>')
def read_version_image(doc_id, commit, name):
	"""A picture as it was in a version (it may not be in the document's folder any more)."""
	if not bookdoc.pictures.IMAGE_SRC_RE.match(f'{documents.IMAGES}/{name}'):
		abort(404)
	data = bookdoc.versions.version_file(docs_dir, saved_document(doc_id).name, commit, f'{documents.IMAGES}/{name}')
	info = bookdoc.image_info(data)
	return Response(data, mimetype='image/png' if info and info[0] == 'png' else 'image/jpeg')


@app.get('/api/compare/<doc_id>')
def compare_versions(doc_id):
	"""What changed in a document between two versions (?from=…&to=…, each a version's commit, or
	"now" for the document as it is on disk), word by word: as text, or with &as=xml, as the XML
	it is saved as. See bookdoc/compare.py."""
	folder = saved_document(doc_id)

	def blocks(which):
		if which == 'now':
			return document_blocks(folder)
		return bookdoc.read_document(bookdoc.versions.version_document(docs_dir, folder.name, which).decode('utf-8'))

	old, new = blocks(request.args.get('from', '')), blocks(request.args.get('to', 'now'))
	if request.args.get('as') == 'xml':
		# (written afresh, so that a version saved as HTML compares as the XML it would be now)
		rows = bookdoc.compare.compare_lines(bookdoc.blocks_to_xml(old), bookdoc.blocks_to_xml(new))
	else:
		rows = bookdoc.compare.compare(old, new)
	return jsonify(rows=rows, summary=bookdoc.compare.summary(rows))


def readable_time(iso: str) -> str:
	"""A version's time as the editor shows it: "Nov 13, 2026, 7:14 PM"."""
	when = datetime.fromisoformat(iso)
	return f"{when:%b} {when.day}, {when.year}, {when.hour % 12 or 12}:{when:%M} {'AM' if when.hour < 12 else 'PM'}"


@app.post('/api/restore/<doc_id>/<commit>')
def restore_version(doc_id, commit):
	"""Make an earlier version the document's text again. The text as it was is kept as a version
	first (if it isn't one already), and the restored text is kept as a new version after, so
	restoring loses nothing and can itself be undone by restoring."""
	folder = saved_document(doc_id)
	listed = {version['id']: version for version in bookdoc.versions.versions(docs_dir, folder.name)}
	if commit not in listed:
		raise bookdoc.versions.NoSuchVersion(commit)
	old = listed[commit]
	kept = bookdoc.versions.save_version(docs_dir, folder.name, 'Before restoring an earlier version')
	bookdoc.versions.restore_files(docs_dir, folder.name, commit)
	write_document(folder, document_text(folder))  # in the form documents are saved in now
	when = readable_time(old['date'])
	note = '' if old['message'] == 'Saved version' else f': {old["message"]}'
	restored = bookdoc.versions.save_version(docs_dir, folder.name, f'Restored the version of {when}{note}')
	return jsonify(restored=restored, kept=kept)


@app.get('/documents/<path:name>')
def read_document_file(name):
	# the folder exactly as it is on disk: a saved document here looks as it would opened from Explorer
	return send_from_directory(docs_dir, name)


@app.get('/doc/<doc_id>/images/<path:name>')
def read_image(doc_id, name):
	# a document refers to its pictures as "images/<file>", relative to its own folder
	return send_from_directory(document_dir(doc_id) / documents.IMAGES, name)


@app.post('/api/image')
def save_image():
	"""Store an uploaded picture in its document's images folder (?doc=ID) and say what to call it."""
	folder = document_dir(request.args.get('doc') or '')
	data = request.get_data()
	if not bookdoc.image_info(data):
		abort(415, 'only PNG and JPEG pictures can be used')
	name = bookdoc.store_image(folder / documents.IMAGES, Path(request.args.get('name') or 'picture').stem, data)
	return jsonify(src=f'{documents.IMAGES}/{name}')


@app.post('/api/import')
def import_rtf():
	"""Turn an uploaded RTF file into the editor's blocks, with a report. Saves only its pictures,
	into the folder of the document it is to become (?doc=ID)."""
	folder = document_dir(request.args.get('doc') or '')
	stem = Path(request.args.get('name') or 'imported').stem
	handle, temp = tempfile.mkstemp(suffix='.rtf')
	try:
		with os.fdopen(handle, 'wb') as f:
			f.write(request.get_data())
		blocks, report = rtfimport.import_rtf(
			temp, store_picture=lambda data, kind: f'{documents.IMAGES}/' + bookdoc.store_image(folder / documents.IMAGES, stem, data))
	except ImportError as error:
		return jsonify(error=str(error)), 500
	except Exception as error:
		return jsonify(error=f'the file could not be read as RTF ({type(error).__name__}: {error})'), 400
	finally:
		os.unlink(temp)
	return jsonify(html=bookdoc.blocks_to_html(blocks), report=report.to_dict())


# ?format= for /api/export: (media type, document folder and name -> the file's bytes). The
# editor's Save dialog names the same formats and types (EXPORTS in static/editor/documents.js).
EXPORTS = {
	'html': ('text/html', lambda folder, name: bookdoc.printable_html(
		document_blocks(folder), folder, title=name, senders=documents.read_senders(folder)).encode('utf-8')),
	'docx': (bookdoc.DOCX_TYPE, lambda folder, name: bookdoc.to_docx(
		document_blocks(folder), base_dir=folder, senders=documents.read_senders(folder))),
	'rtf': ('application/rtf', lambda folder, name: bookdoc.to_rtf(
		document_blocks(folder), base_dir=folder, senders=documents.read_senders(folder)).encode('ascii')),
	'md': ('text/markdown', lambda folder, name: bookdoc.to_markdown(document_blocks(folder)).encode('utf-8')),
}


@app.post('/api/export/<doc_id>')
def export_doc(doc_id):
	"""The document as a printable page, a .docx, RTF or Markdown. The editor saves it where the user chooses."""
	folder = saved_document(doc_id)
	if request.args.get('format', 'rtf') not in EXPORTS:
		abort(400, 'unknown format')
	kind, make = EXPORTS[request.args.get('format', 'rtf')]
	return Response(make(folder, documents.read_name(folder)), mimetype=kind)


@app.get('/print/<doc_id>')
def print_doc(doc_id):
	"""The document as a page to print or save as PDF; the print dialog opens once it has loaded."""
	folder = saved_document(doc_id)
	html = bookdoc.printable_html(
		document_blocks(folder), folder, title=documents.read_name(folder),
		print_now=True, senders=documents.read_senders(folder))
	return Response(html, mimetype='text/html')


@app.after_request
def no_cache(response):
	# the documents folder changes as you work (documents, book.css), so it is never cached either
	live = ('/api', '/styles.css', '/static', '/document', '/documents', '/print')
	response.headers['Cache-Control'] = 'no-store' if request.path.startswith(live) or request.path == '/' else 'max-age=86400'
	return response


def rename_old_files():
	"""A document's file was first called chapter.html, then document.html (see
	convert_html_documents, which comes next). Its versions from before keep the old name, which
	versions.py allows for."""
	for folder in docs_dir.iterdir():
		old = folder / documents.OLD_DOCUMENT_FILE
		if documents.is_id(folder.name) and old.is_file() and not documents.document_file(folder):
			os.replace(old, folder / HTML_DOCUMENT)


def convert_html_documents():
	"""Save each document still in HTML (document.html, from before format 3) as document.xml.
	Nothing is deleted: each HTML file is moved into a backup folder, XML_BACKUP, under the
	document's ID. A file holding something the format has no place for is left as it is, and
	said so: the editor opens it as it always did (passing over what it can't hold), and its
	first save makes it XML."""
	moved = []
	for folder in sorted(docs_dir.iterdir()):
		html = folder / HTML_DOCUMENT
		if not (documents.is_id(folder.name) and html.is_file()) or (folder / DOCUMENT).exists():
			continue
		try:
			blocks = bookdoc.read_document(html.read_text(encoding='utf-8'), strict=True)
		except (bookdoc.UnknownContent, OSError, UnicodeDecodeError) as error:
			print(f'{folder.name}/{HTML_DOCUMENT}: left as HTML ({error})', flush=True)
			continue
		write_atomic(folder / DOCUMENT, bookdoc.document_xml(blocks))
		backup = docs_dir / XML_BACKUP / folder.name
		backup.mkdir(parents=True, exist_ok=True)
		kept, number = backup / HTML_DOCUMENT, 2
		while kept.exists():
			kept, number = backup / f'document ({number}).html', number + 1
		os.replace(html, kept)
		moved.append(folder.name)
	if moved:
		print(f'Saved {len(moved)} document(s) as XML; the HTML files as they were are in {docs_dir / XML_BACKUP}', flush=True)


def migrate_flat_folder():
	"""Give each document of a folder from before documents had folders (.html files side by side,
	sharing images/ and senders.json) a folder of its own, named by a new ID, holding the file
	as document.xml, its name (the old file name), the colors of its senders and copies of its
	pictures. Nothing is deleted: the old files are moved into a backup folder, BACKUP."""
	old = sorted(docs_dir.glob('*.html'))
	if not old:
		return
	backup, number = docs_dir / BACKUP, 2
	while backup.exists():
		backup, number = docs_dir / f'{BACKUP} ({number})', number + 1
	taken = {document['name'].casefold() for document in documents.list_documents(docs_dir)}
	for path in old:
		text = path.read_text(encoding='utf-8')
		blocks = bookdoc.parse_html(bookdoc.body_of(text))
		name, number = path.stem, 2
		while name.casefold() in taken:
			name, number = f'{path.stem} ({number})', number + 1
		taken.add(name.casefold())
		folder = docs_dir / documents.new_id(docs_dir)
		(folder / documents.IMAGES).mkdir(parents=True)
		for src in documents.picture_srcs(blocks):
			if bookdoc.pictures.IMAGE_SRC_RE.match(src) and (docs_dir / src).is_file():
				shutil.copy2(docs_dir / src, folder / src)
		senders = bookdoc.senders_of(text, docs_dir)
		write_atomic(folder / SENDERS, documents.senders_text(senders))
		write_atomic(folder / DOCUMENT, bookdoc.document_xml(blocks))
		write_atomic(folder / NAME, name + '\n')
		print(f'{path.name}: now the document "{name}", in {folder.name}', flush=True)
	backup.mkdir()
	for path in [*old, docs_dir / bookdoc.SENDERS_FILE, docs_dir / documents.IMAGES]:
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
	rename_old_files()
	convert_html_documents()
	sync_book_css()
	print(f'Documents folder: {docs_dir}')
	print(f'Open http://{HOST}:{port}', flush=True)
	try:
		make_server(HOST, port, app, threaded=True).serve_forever()
	except KeyboardInterrupt:
		pass


if __name__ == '__main__':
	parser = argparse.ArgumentParser(description='Book editor server')
	parser.add_argument('folder', nargs='?', help='folder holding your documents (default: documents)')
	parser.add_argument('-p', '--port', type=int, default=PORT, help=f'server port number (default: {PORT})')
	args = parser.parse_args()
	if os.environ.get(CHILD_ENV):
		if args.folder:
			docs_dir = Path(args.folder).resolve()
		serve(args.port)
	else:
		supervise(args.port)
