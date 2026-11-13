"""The documents folder: one folder per chapter, named by an ID that never changes.

	<documents>/
		book.css            written by the editor (see css.py), shared by every chapter
		<id>/               eight hex digits, given when the chapter is first saved
			chapter.html    the chapter itself (see format.py)
			name.txt        its name, as the editor shows it: one line
			senders.txt     the colors of its email senders (see below)
			images/         its pictures, which chapter.html refers to as images/<file>

A chapter's name is only for showing: renaming it rewrites name.txt and nothing moves, so
its history (and anything else that knows it by its ID) is never broken by a rename.

senders.txt has one sender a line, the color first and the name after it, as written in
From lines (capitals and spacing don't matter):

	#b3261e  ALICE
	#1a5fb4  Bob Smith

Blank lines, and lines that aren't a color then a name, are passed over.

This module reads the folder and works out paths; the server does the writing (app.py,
write_atomic), so every file is written whole or not at all.
"""
import re
import secrets
from pathlib import Path

from .styles import clean_senders

CHAPTER_FILE = 'chapter.html'
NAME_FILE = 'name.txt'
SENDERS_TEXT = 'senders.txt'
IMAGES = 'images'

ID_RE = re.compile(r'^[0-9a-f]{8}$')
NAME_RE = re.compile(r'^[\w\- .()]+$')  # a chapter's name: what can be a file name everywhere


def is_id(value) -> bool:
	return bool(value and ID_RE.match(value))


def new_id(root) -> str:
	"""An ID no chapter in the folder has (nor any folder there)."""
	while True:
		chapter_id = secrets.token_hex(4)
		if not (Path(root) / chapter_id).exists():
			return chapter_id


def chapter_folder(root, chapter_id) -> Path:
	if not is_id(chapter_id):
		raise ValueError(f'not a chapter ID: {chapter_id!r}')
	return Path(root) / chapter_id


def read_name(folder) -> str:
	try:
		name = (Path(folder) / NAME_FILE).read_text(encoding='utf-8').strip()
	except OSError:
		name = ''
	return name or Path(folder).name


def list_chapters(root) -> list[dict]:
	"""Every chapter in the folder, by name: [{'id', 'name'}]. A folder without a chapter.html
	(pictures added to a chapter that was never saved) isn't one."""
	chapters = [
		{'id': folder.name, 'name': read_name(folder)}
		for folder in Path(root).iterdir()
		if folder.is_dir() and is_id(folder.name) and (folder / CHAPTER_FILE).is_file()]
	return sorted(chapters, key=lambda chapter: (chapter['name'].casefold(), chapter['id']))


def find_by_name(root, name, but=None):
	"""The ID of the chapter called name (capitals aside), other than but, or None."""
	wanted = name.strip().casefold()
	return next((c['id'] for c in list_chapters(root) if c['name'].casefold() == wanted and c['id'] != but), None)


# ---------------------------------------------------------------- senders.txt

_SENDER_LINE = re.compile(r'^\s*(#[0-9a-fA-F]{6})\s+(\S.*?)\s*$')


def parse_senders(text: str) -> list[dict]:
	senders = []
	for line in text.splitlines():
		match = _SENDER_LINE.match(line)
		if match:
			senders.append({'name': match.group(2), 'color': match.group(1)})
	return clean_senders(senders)


def senders_text(senders) -> str:
	return ''.join(f"{s['color']}  {' '.join(s['name'].split())}\n" for s in clean_senders(senders))


def read_senders(folder) -> list[dict]:
	try:
		return parse_senders((Path(folder) / SENDERS_TEXT).read_text(encoding='utf-8'))
	except OSError:
		return []


def picture_srcs(blocks) -> list[str]:
	"""The src of every picture in a document's blocks, in order, each once."""
	srcs = []
	for block in blocks:
		figures = block['figures'] if block['type'] == 'figures' else [block] if block['type'] == 'figure' else []
		srcs += [figure['src'] for figure in figures if figure.get('src')]
	return list(dict.fromkeys(srcs))
