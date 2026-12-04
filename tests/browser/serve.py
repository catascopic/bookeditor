"""The editor's browser smoke test: the editor served on a fresh copy of the test sample.

	python tests/browser/serve.py [--port 8766]

then open http://127.0.0.1:8766/?smoke in a browser. Each load with ?smoke starts again from a
fresh documents folder (tests/sample.html, its pictures and a second document) and runs smoke.js in the
page, which works every part of the editor through its buttons, menus and keys and compares
what it sees with expected.json. The result shows on the page, and as window.smokeResult.

After a change meant to alter what the editor does, check the differences it lists, then load
?smoke&record to make what it sees now the expected results (and commit expected.json).

Without ?smoke this is just the editor, on that folder. It never touches your own documents,
and it doesn't restart itself when code changes: start it again after editing a .py file.
"""
import argparse
import json
import os
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path

from flask import jsonify, request, send_from_directory

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent.parent))
import app  # noqa: E402  (the editor's server, run here on the test folder)
import bookdoc  # noqa: E402
from tests.support import PICTURES, SAMPLE, png  # noqa: E402

# a second document, for importing sender colors from: ALICE in another color than the sample's, and BOB
SEQUEL = (
	'<script type="application/json" id="senders">[{"name": "ALICE", "color": "#1a5fb4"}, {"name": "BOB", "color": "#26734d"}]</script>\n'
	'<h1>The Sequel</h1>\n')

# the documents' IDs, fixed so that the test can name them (see bookdoc/documents.py)
SAMPLE_ID, SEQUEL_ID = '5a3b1e00', '5e9fe100'

EXPECTED = HERE / 'expected.json'
SMOKE = '/api/smoke/'  # under /api, so the server never lets the browser cache it


def _writable_then_again(function, path, error):
	"""For rmtree: Git keeps its objects read-only, which Windows won't delete; anything still in use is left."""
	try:
		os.chmod(path, stat.S_IWRITE)
		function(path)
	except OSError:
		pass


def fresh_folder(folder: Path):
	"""The documents folder as the smoke test expects it: the sample, with its pictures, and the
	sequel, each a document in a folder of its own, and nothing else."""
	# (the page being left may still be saving into it as it closes: wait for that to finish)
	for _ in range(50):
		shutil.rmtree(folder, onexc=_writable_then_again)
		if not folder.exists():
			break
		time.sleep(0.05)
	folder.mkdir(parents=True)
	for doc_id, name, text in ((SAMPLE_ID, 'Sample', SAMPLE), (SEQUEL_ID, 'Sequel', SEQUEL)):
		(folder / doc_id / 'images').mkdir(parents=True)
		if doc_id == SAMPLE_ID:
			for picture, size in PICTURES.items():
				(folder / doc_id / 'images' / picture).write_bytes(png(*size))
		app.write_document(folder / doc_id, text)
		app.write_atomic(folder / doc_id / app.NAME, name + '\n')
	app.sync_book_css()


def smoke_page():
	return request.path == '/' and 'smoke' in request.args


@app.app.before_request
def start_again():
	if smoke_page():
		fresh_folder(app.docs_dir)


@app.app.after_request
def add_smoke_test(response):
	if smoke_page():
		page = response.get_data(as_text=True)
		response.set_data(page.replace('</body>', f'<script type="module" src="{SMOKE}smoke.js"></script>\n</body>'))
	return response


@app.app.get(f'{SMOKE}sample-as-written')
def sample_as_written():
	"""The sample as bookdoc saves it: what the editor's save of it should come to, exactly."""
	return bookdoc.document_xml(bookdoc.parse_html(SAMPLE))


@app.app.get(f'{SMOKE}sample-as-markdown')
def sample_as_markdown():
	"""The sample as its Markdown export should be, exactly."""
	return bookdoc.to_markdown(bookdoc.parse_html(SAMPLE))


@app.app.get(f'{SMOKE}sample-source')
def sample_source():
	"""The sample as the editor is sent it, to put it back after a step that saved changes to it."""
	return SAMPLE


@app.app.get(f'{SMOKE}<path:name>')
def smoke_file(name):
	return send_from_directory(HERE, name)


@app.app.put(f'{SMOKE}expected.json')
def record_expected():
	EXPECTED.write_text(
		json.dumps(request.get_json(force=True), indent='\t', ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
	return jsonify(recorded=str(EXPECTED))


if __name__ == '__main__':
	parser = argparse.ArgumentParser(description="Serve the editor for its browser smoke test")
	parser.add_argument('-p', '--port', type=int, default=8766, help='port (default 8766)')
	args = parser.parse_args()
	# one folder, emptied and filled afresh on every start and every ?smoke, so nothing piles up
	# however the server is stopped
	app.docs_dir = Path(tempfile.gettempdir()) / 'bookeditor-smoke'
	fresh_folder(app.docs_dir)
	print(f'Smoke test: http://{app.HOST}:{args.port}/?smoke  (to record new expected results: ?smoke&record)')
	app.serve(args.port)
