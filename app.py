"""Book editor: a small local web app.

	python app.py [folder-with-your-chapters] [--port N]

then open http://127.0.0.1:8765 in a browser.  The server restarts itself when a .py file
changes, and on Ctrl+C (press it twice to quit).  Documents are the .html files in the folder
(default: documents).  The File menu prints (or saves a PDF), and exports a page that stands
alone (.html), a .docx for Google Docs, or RTF, each saved wherever you choose.
"""
import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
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
NAME_RE = re.compile(r'^[\w\- .()]+\.html$')
REPLACE_TRIES, REPLACE_WAIT = 10, 0.05  # write_atomic: tries at replacing a file, seconds between

app = Flask(__name__, static_folder=None)
docs_dir = HERE / 'documents'


def doc_path(name: str) -> Path:
	if not NAME_RE.match(name) or name.startswith('.'):
		abort(400, 'bad file name')
	return docs_dir / name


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
	"""Keep the documents folder's book.css in step with styles.json and the senders.

	It is only for reading the chapters outside the editor, so failing to write it never
	fails a save: it is tried again on the next one.
	"""
	path = docs_dir / bookdoc.BOOK_CSS
	css = bookdoc.book_css(bookdoc.load_senders(docs_dir))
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
	names = sorted((p.name for p in docs_dir.glob('*.html')), key=str.lower)
	return jsonify(folder=str(docs_dir), files=names)


@app.get('/api/doc/<name>')
def read_doc(name):
	path = doc_path(name)
	if not path.exists():
		abort(404)
	# the editor only ever sees the blocks; the wrapper around them is ours to write
	return Response(bookdoc.body_of(path.read_text(encoding='utf-8')), mimetype='text/plain')


@app.errorhandler(bookdoc.UnknownContent)
def unknown_content(error):
	# a document holding something the file format can't: not written, rather than have it lost
	return jsonify(error=str(error)), 400


@app.put('/api/doc/<name>')
def save_doc(name):
	path = doc_path(name)
	if request.args.get('new') and path.exists():
		abort(409, 'file already exists')
	write_atomic(path, bookdoc.wrap_document(request.get_data(as_text=True), fallback_title=path.stem, base_dir=docs_dir))
	sync_book_css()
	return jsonify(saved=str(path))


@app.post('/api/rename/<name>')
def rename_doc(name):
	"""Give a document a new name (?to=new.html): the file moves, and its <title> is written afresh."""
	path, target = doc_path(name), doc_path(request.args.get('to') or '')
	if not path.exists():
		abort(404)
	if target.exists() and not os.path.samefile(path, target):  # (the same file: only the capitals change)
		abort(409, 'a document with that name already exists')
	# worked out before the move, so a file that can't be read stays where it was
	text = bookdoc.wrap_document(bookdoc.body_of(path.read_text(encoding='utf-8')), fallback_title=target.stem, base_dir=docs_dir)
	os.replace(path, target)
	write_atomic(target, text)
	return jsonify(renamed=target.name)


@app.get('/documents/<path:name>')
def read_document_file(name):
	# the folder exactly as it is on disk: a saved chapter here looks as it would opened from Explorer
	return send_from_directory(docs_dir, name)


@app.get('/api/senders')
def read_senders():
	return jsonify(senders=bookdoc.load_senders(docs_dir))


@app.put('/api/senders')
def save_senders():
	senders = bookdoc.clean_senders(request.get_json(force=True))
	write_atomic(docs_dir / bookdoc.SENDERS_FILE, json.dumps(senders, indent='\t', ensure_ascii=False) + '\n')
	sync_book_css()
	return jsonify(senders=senders)


@app.get('/images/<path:name>')
def read_image(name):
	# documents refer to their pictures as "images/<file>", relative to the documents folder
	return send_from_directory(docs_dir / 'images', name)


@app.post('/api/image')
def save_image():
	"""Store an uploaded picture in <documents>/images and say what to call it."""
	data = request.get_data()
	if not bookdoc.image_info(data):
		abort(415, 'only PNG and JPEG pictures can be used')
	name = bookdoc.store_image(docs_dir / 'images', Path(request.args.get('name') or 'picture').stem, data)
	return jsonify(src=f'images/{name}')


@app.post('/api/import')
def import_rtf():
	"""Turn an uploaded RTF file into the editor's blocks, with a report. Saves only its pictures."""
	stem = Path(request.args.get('name') or 'imported').stem
	handle, temp = tempfile.mkstemp(suffix='.rtf')
	try:
		with os.fdopen(handle, 'wb') as f:
			f.write(request.get_data())
		blocks, report = rtfimport.import_rtf(
			temp, store_picture=lambda data, kind: 'images/' + bookdoc.store_image(docs_dir / 'images', stem, data))
	except ImportError as error:
		return jsonify(error=str(error)), 500
	except Exception as error:
		return jsonify(error=f'the file could not be read as RTF ({type(error).__name__}: {error})'), 400
	finally:
		os.unlink(temp)
	return jsonify(html=bookdoc.blocks_to_html(blocks), report=report.to_dict())


# ?format= for /api/export: (media type, document text and path -> the file's bytes). The
# editor's Save dialog names the same formats and types (EXPORTS in static/editor/documents.js).
EXPORTS = {
	'html': ('text/html', lambda html, path: bookdoc.printable_html(html, path.parent, fallback_title=path.stem).encode('utf-8')),
	'docx': (bookdoc.DOCX_TYPE, lambda html, path: bookdoc.html_to_docx(html, base_dir=path.parent)),
	'rtf': ('application/rtf', lambda html, path: bookdoc.html_to_rtf(html, base_dir=path.parent).encode('ascii')),
}


@app.post('/api/export/<name>')
def export_doc(name):
	"""The document as a printable page, a .docx or RTF. The editor saves it where the user chooses."""
	path = doc_path(name)
	if not path.exists():
		abort(404)
	if request.args.get('format', 'rtf') not in EXPORTS:
		abort(400, 'unknown format')
	kind, make = EXPORTS[request.args.get('format', 'rtf')]
	return Response(make(path.read_text(encoding='utf-8'), path), mimetype=kind)


@app.get('/print/<name>')
def print_doc(name):
	"""The document as a page to print or save as PDF; the print dialog opens once it has loaded."""
	path = doc_path(name)
	if not path.exists():
		abort(404)
	html = bookdoc.printable_html(path.read_text(encoding='utf-8'), path.parent, fallback_title=path.stem, print_now=True)
	return Response(html, mimetype='text/html')


@app.after_request
def no_cache(response):
	# the documents folder changes as you work (chapters, book.css), so it is never cached either
	live = ('/api', '/styles.css', '/static', '/images', '/documents', '/print')
	response.headers['Cache-Control'] = 'no-store' if request.path.startswith(live) or request.path == '/' else 'max-age=86400'
	return response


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
