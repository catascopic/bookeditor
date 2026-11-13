"""What is done to text as it is written out, as the editor does when it is typed: thin
spaces between touching quotes, plain spaces at the edges of bold and italic, and
T-junction hyphens kept from breaking.
"""
import re


# ---------------------------------------------------------------- typography

QUOTE_GAP = '\u202f'  # narrow no-break space


_DOUBLE, _SINGLE = '\u201c\u201d', '\u2018\u2019'


_QUOTES_TOUCHING = re.compile(f'(?<=[{_DOUBLE}])(?=[{_SINGLE}])|(?<=[{_SINGLE}])(?=[{_DOUBLE}])')


def _quote_kind(char):
	return 'double' if char in _DOUBLE else 'single' if char in _SINGLE else None


def space_quotes(runs):
	"""runs with a thin no-break space wherever a single and a double curly quote touch.

	The editor puts one in as such quotes are typed (“‘ becomes “ ‘); this does the same for
	text that came another way, also where the two are in differently formatted runs. Quotes
	already spaced are left as they are, and so are inline code and footnote markers.
	"""
	out = []
	for text, marks in runs:
		if 'code' in marks or 'fnref' in marks:
			out.append((text, marks))
			continue
		text = _QUOTES_TOUCHING.sub(QUOTE_GAP, text)
		if text and out and 'code' not in out[-1][1] and 'fnref' not in out[-1][1] and out[-1][0]:
			before, after = _quote_kind(out[-1][0][-1]), _quote_kind(text[0])
			if before and after and before != after:
				text = QUOTE_GAP + text
		out.append((text, marks))
	return out


# A word that starts with one letter or digit and a hyphen (T-junction, X-ray, e-book, 3-D)
# is never broken at that hyphen: a line ending in "T-" reads badly. The editor keeps such
# words together on screen; the export writes the hyphen as RTF's non-breaking hyphen.
SHORT_PREFIX_HYPHEN = re.compile(r'(?<![\w-])([^\W_])-(?=[^\W_])')


_EDGE_MARKS = frozenset({'b', 'i', 'code'})


def plain_edge_spaces(runs):
	"""runs with the spaces at the edges of bold, italic and inline-code text made plain.

	A space only keeps such a mark where the text on both sides of it has the mark too (the
	space inside an italic phrase). Footnote markers count as plain text.
	"""
	marks_of = lambda i: runs[i][1] if 0 <= i < len(runs) and 'fnref' not in runs[i][1] else frozenset()
	pieces = []
	for k, (text, marks) in enumerate(runs):
		styled = marks & _EDGE_MARKS
		if 'fnref' in marks or not styled:
			pieces.append((text, marks))
		elif not text.strip():
			pieces.append((text, marks - (styled - (marks_of(k - 1) & marks_of(k + 1)))))
		else:
			lead = text[:len(text) - len(text.lstrip())]
			trail = text[len(text.rstrip()):]
			if lead:
				pieces.append((lead, marks - (styled - marks_of(k - 1))))
			pieces.append((text[len(lead):len(text) - len(trail)], marks))
			if trail:
				pieces.append((trail, marks - (styled - marks_of(k + 1))))
	out = []
	for text, marks in pieces:  # join neighbours that now look alike
		if out and out[-1][1] == marks and 'fnref' not in marks:
			out[-1] = (out[-1][0] + text, marks)
		else:
			out.append((text, marks))
	return out
