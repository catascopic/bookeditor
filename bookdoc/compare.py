"""Two versions of a document compared, word by word, as tracked changes would show them.

The documents are compared as text, in reading order: each heading, paragraph, box line, caption
and footnote is one paragraph here (formatting such as bold or italic is left out: only the
words count). First the paragraphs of the two are lined up, so that one added, removed or moved
doesn't throw out the rest; then each pair of paragraphs that changed is compared word by word.
Git compares lines, which for prose means whole paragraphs: this is why it is done here.

compare_lines does the same with the documents' XML as saved (one block a line, formatting and
all), each tag and each &entity; a piece of its own as a word is: a word made italic shows as
<i> and </i> put in around it.

compare(old_blocks, new_blocks) gives a list of rows, in the order of the newer one:

	{'kind': 'same' | 'changed' | 'added' | 'removed', 'label': 'Chapter' | 'Message' | …,
	 'parts': [{'op': 'same' | 'ins' | 'del', 'text': …}, …]}
"""
import re
from difflib import SequenceMatcher

from .format import _plain, footnote_numbers

SIMILAR = 0.5  # how alike two paragraphs must be (difflib's ratio) to be shown as one, changed


def paragraphs(blocks) -> list[tuple[str, str]]:
	"""The text of a document's blocks, one (label, text) a paragraph, in reading order."""
	numbers = footnote_numbers(blocks)

	def text(runs):
		return ''.join(f'[{numbers.get(t, "?")}]' if 'fnref' in marks else t for t, marks in runs)

	out = []
	for block in blocks:
		kind = block['type']
		if kind in ('chapter', 'section', 'body', 'code'):
			out.append(({'chapter': 'Chapter', 'section': 'Section', 'body': '', 'code': 'Code'}[kind], text(block['runs'])))
		elif kind == 'dinkus':
			out.append(('', '* * *'))
		elif kind in ('journal', 'casebook'):
			label = kind.capitalize()
			out += [(label, text(block[part])) for part in ('title', 'subtitle') if block.get(part)]
			out += [(label, text(runs)) for runs in block['paras']]
		elif kind == 'suspects':
			for suspect in block['suspects']:
				out.append(('Suspect', f"{_plain(suspect['name'])} {'★' * suspect['level']}"))
				out += [('Suspect', text(runs)) for runs in suspect['paras']]
		elif kind == 'email':
			out.append(('Message', f"From: {_plain(block['from'])}   To: {_plain(block['to'])}"))
			out += [('Message', text(runs)) for runs in block['paras']]
		elif kind in ('figure', 'figures'):
			for figure in block['figures'] if kind == 'figures' else [block]:
				name = (figure.get('src') or '').rsplit('/', 1)[-1]
				out.append(('Picture', f'{name}: {text(figure["runs"])}' if figure['runs'] else name))
		elif kind == 'footnotes':
			for note in block['notes']:
				number = numbers.get(note['id'], '?')
				out += [('Footnote', f'{number}. {text(runs)}' if i == 0 else text(runs)) for i, runs in enumerate(note['paras'])]
	return out


_WORD = re.compile(r'\s+|\w+(?:[\'’]\w+)*|[^\w\s]')


def words(text) -> list[str]:
	"""Words, spaces and punctuation, each a piece of its own ("don't" stays one word)."""
	return _WORD.findall(text)


_MARKUP_PIECE = re.compile(r'<[^>]*>|&[#\w]+;|\s+|\w+(?:[\'’]\w+)*|[^\w\s]')


def markup_pieces(text) -> list[str]:
	"""As words, but each tag and each &entity; whole."""
	return _MARKUP_PIECE.findall(text)


def _parts(*pieces):
	"""Join neighboring pieces with the same op."""
	parts = []
	for op, text in pieces:
		if not text:
			continue
		if parts and parts[-1]['op'] == op:
			parts[-1]['text'] += text
		else:
			parts.append({'op': op, 'text': text})
	return parts


def compare_text(old: str, new: str, split=words) -> list[dict]:
	"""One paragraph's change, word by word (or piece by piece, as split has it), as parts."""
	a, b = split(old), split(new)
	pieces = []
	for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
		if op == 'equal':
			pieces.append(('same', ''.join(a[i1:i2])))
		else:
			pieces += [('del', ''.join(a[i1:i2])), ('ins', ''.join(b[j1:j2]))]
	return _parts(*pieces)


def _similar(a, b, split) -> float:
	return SequenceMatcher(None, split(a), split(b), autojunk=False).ratio()


def _pair_up(old, new, split):
	"""Rows for a stretch of paragraphs that differ: each old one paired with the new one most
	like it, keeping their order, if they are alike enough; the rest removed or added."""
	rows, j = [], 0
	for i, (label, text) in enumerate(old):
		# the closest of the new paragraphs not yet used, if it is close enough
		best, score = None, SIMILAR
		for k in range(j, len(new)):
			ratio = _similar(text, new[k][1], split)
			if ratio >= score:
				best, score = k, ratio
		if best is None:
			rows.append({'kind': 'removed', 'label': label, 'parts': _parts(('del', text))})
			continue
		rows += [{'kind': 'added', 'label': l, 'parts': _parts(('ins', t))} for l, t in new[j:best]]
		rows.append({'kind': 'changed', 'label': new[best][0] or label, 'parts': compare_text(text, new[best][1], split)})
		j = best + 1
	rows += [{'kind': 'added', 'label': l, 'parts': _parts(('ins', t))} for l, t in new[j:]]
	return rows


def compare(old_blocks, new_blocks) -> list[dict]:
	return compare_paragraphs(paragraphs(old_blocks), paragraphs(new_blocks))


def compare_lines(old: str, new: str) -> list[dict]:
	"""Two documents' blocks as saved (see xmlformat.py: one block a line), compared line by line,
	then piece by piece."""
	def lines(markup):
		return [('', line) for line in markup.splitlines() if line.strip()]
	return compare_paragraphs(lines(old), lines(new), markup_pieces)


def compare_paragraphs(old, new, split=words) -> list[dict]:
	"""Rows for two lists of (label, text): lined up, then the ones that differ compared."""
	rows = []
	matcher = SequenceMatcher(None, [t for _, t in old], [t for _, t in new], autojunk=False)
	for op, i1, i2, j1, j2 in matcher.get_opcodes():
		if op == 'equal':
			rows += [{'kind': 'same', 'label': l, 'parts': _parts(('same', t))} for l, t in new[j1:j2]]
		else:
			rows += _pair_up(old[i1:i2], new[j1:j2], split)
	return rows


def summary(rows) -> dict:
	"""How many paragraphs changed, were added and removed, and words put in and taken out."""
	count = {kind: sum(row['kind'] == kind for row in rows) for kind in ('changed', 'added', 'removed')}
	for op, key in (('ins', 'words_added'), ('del', 'words_removed')):
		count[key] = sum(len(re.findall(r'\w+', re.sub(r'<[^>]*>|&[#\w]+;', ' ', part['text'])))
			for row in rows for part in row['parts'] if part['op'] == op)  # (in HTML, words of text only)
	return count
