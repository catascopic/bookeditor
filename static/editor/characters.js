import { $, editor } from './common.js'

// ---------------------------------------------------------------- characters to check
//
// Tools > Check characters: characters that come in by accident and are hard to see, found in
// the open document and listed beside the page by kind, each with a fix (Fix all for a kind).
// A fix is an ordinary edit: it can be undone, and the document saves itself as usual.
//
// What is looked for: odd spaces and runs of them, invisible characters, soft hyphens,
// direction marks, control characters, text garbled by the wrong encoding, private-use
// characters (from symbol fonts), and look-alikes (ligatures, full-width letters, a Cyrillic or
// Greek letter in a Latin word). Left alone: what the editor puts in itself (the narrow no-break
// space between two quotes), and code blocks' own spacing.

// the spaces other than the plain one
const SPACES = '\\t\\u00a0\\u2000-\\u200a\\u202f\\u205f\\u3000'
const ANY_SPACE = `[ ${SPACES}]`

// what a character is called, where it would otherwise be invisible or look like another
const NAMES = {
	' ': 'space', '\t': 'tab', '\u00a0': 'no-break space', '\u2000': 'en quad', '\u2001': 'em quad',
	'\u2002': 'en space', '\u2003': 'em space', '\u2004': 'three-per-em space', '\u2005': 'four-per-em space',
	'\u2006': 'six-per-em space', '\u2007': 'figure space', '\u2008': 'punctuation space', '\u2009': 'thin space',
	'\u200a': 'hair space', '\u202f': 'narrow no-break space', '\u205f': 'math space', '\u3000': 'ideographic space',
	'\u200b': 'zero-width space', '\u200c': 'zero-width non-joiner', '\u200d': 'zero-width joiner', '\u2060': 'word joiner',
	'\ufeff': 'byte order mark', '\u00ad': 'soft hyphen', '\u200e': 'left-to-right mark', '\u200f': 'right-to-left mark',
	'\u061c': 'Arabic letter mark', '\u202a': 'left-to-right embedding', '\u202b': 'right-to-left embedding',
	'\u202c': 'pop directional formatting', '\u202d': 'left-to-right override', '\u202e': 'right-to-left override',
	'\u2066': 'left-to-right isolate', '\u2067': 'right-to-left isolate', '\u2068': 'first strong isolate',
	'\u2069': 'pop directional isolate', '\u2028': 'line separator', '\u2029': 'paragraph separator',
	'\ufffd': 'replacement character', '\r': 'carriage return',
}
// short forms, for showing the character in place
const SHORT = {
	' ': '\u00b7', '\t': 'TAB', '\u00a0': 'NBSP', '\u2002': 'ENSP', '\u2003': 'EMSP', '\u2007': 'FIGSP', '\u2009': 'THINSP',
	'\u200a': 'HAIRSP', '\u202f': 'NNBSP', '\u3000': 'IDSP', '\u200b': 'ZWSP', '\u200c': 'ZWNJ', '\u200d': 'ZWJ',
	'\u2060': 'WJ', '\ufeff': 'BOM', '\u00ad': 'SHY', '\u200e': 'LRM', '\u200f': 'RLM', '\u2028': 'LS', '\u2029': 'PS',
	'\r': 'CR',
}
const codePoint = ch => `U+${ch.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}`
const nameOf = ch => NAMES[ch] || codePoint(ch)
const shown = ch => SHORT[ch] ?? (/[\p{L}\p{N}\p{P}\p{S}]/u.test(ch) && !/[\ue000-\uf8ff]/.test(ch) ? ch : codePoint(ch))

// Windows-1252, bytes 0x80-0x9F: the characters a document in it meant by them
const CP1252 = {
	0x80: '\u20ac', 0x82: '\u201a', 0x83: '\u0192', 0x84: '\u201e', 0x85: '\u2026', 0x86: '\u2020', 0x87: '\u2021',
	0x88: '\u02c6', 0x89: '\u2030', 0x8a: '\u0160', 0x8b: '\u2039', 0x8c: '\u0152', 0x8e: '\u017d', 0x91: '\u2018',
	0x92: '\u2019', 0x93: '\u201c', 0x94: '\u201d', 0x95: '\u2022', 0x96: '\u2013', 0x97: '\u2014', 0x98: '\u02dc',
	0x99: '\u2122', 0x9a: '\u0161', 0x9b: '\u203a', 0x9c: '\u0153', 0x9e: '\u017e', 0x9f: '\u0178',
}
const CP1252_BYTE = Object.fromEntries(Object.entries(CP1252).map(([byte, ch]) => [ch, Number(byte)]))

// UTF-8 text read as Windows-1252 ("\u00e2\u20ac\u2122" for "\u2019", "\u00c3\u00a9" for "\u00e9"): what it was, or null
function unmangle(text) {
	const bytes = []
	for (const ch of text) {
		const code = ch.codePointAt(0)
		if (code < 0x100) bytes.push(code)
		else if (ch in CP1252_BYTE) bytes.push(CP1252_BYTE[ch])
		else return null
	}
	try {
		const decoded = new TextDecoder('utf-8', { fatal: true }).decode(new Uint8Array(bytes))
		return decoded !== text && [...decoded].length < [...text].length ? decoded : null
	} catch {
		return null
	}
}

// Cyrillic and Greek letters that look like Latin ones, and the Latin letter each looks like
const LATIN_LOOK = {
	'\u0430': 'a', '\u0435': 'e', '\u043e': 'o', '\u0440': 'p', '\u0441': 'c', '\u0443': 'y', '\u0445': 'x', '\u0456': 'i',
	'\u0458': 'j', '\u0455': 's', '\u0410': 'A', '\u0412': 'B', '\u0415': 'E', '\u041a': 'K', '\u041c': 'M', '\u041d': 'H',
	'\u041e': 'O', '\u0420': 'P', '\u0421': 'C', '\u0422': 'T', '\u0425': 'X', '\u0406': 'I', '\u0408': 'J', '\u0405': 'S',
	'\u03bf': 'o', '\u03bd': 'v', '\u0391': 'A', '\u0392': 'B', '\u0395': 'E', '\u0396': 'Z', '\u0397': 'H', '\u0399': 'I',
	'\u039a': 'K', '\u039c': 'M', '\u039d': 'N', '\u039f': 'O', '\u03a1': 'P', '\u03a4': 'T', '\u03a5': 'Y', '\u03a7': 'X',
}

// The kinds, in the order they are listed. Each finds its own in a paragraph's text and says,
// for each, the fix: { text } to put in its place, { lineBreak: true }, or null (none can be
// worked out). inCode: whether to look in code blocks too.
const KINDS = [
	{
		kind: 'edges', title: 'Spaces at the start or end of a paragraph or line', inCode: false,
		pattern: new RegExp(`^${ANY_SPACE}+|${ANY_SPACE}+$|${ANY_SPACE}+(?=\\n)|(?<=\\n)${ANY_SPACE}+`, 'g'),
		fix: () => ({ text: '' }), says: () => 'taken out',
	},
	{
		kind: 'runs', title: 'Spaces in a row', inCode: false,
		pattern: new RegExp(`${ANY_SPACE}{2,}`, 'g'),
		fix: () => ({ text: ' ' }), says: match => `${[...match].map(nameOf).join(' + ')} \u2192 one space`,
	},
	{
		kind: 'spaces', title: 'Unusual spaces', inCode: false,
		pattern: new RegExp(`[${SPACES}]`, 'g'),
		// (the narrow no-break space the editor puts between two quotes is meant)
		skip: (text, index) => text[index] === '\u202f' && /[\u201c\u201d\u2018\u2019]/.test(text[index - 1] ?? '') && /[\u201c\u201d\u2018\u2019]/.test(text[index + 1] ?? ''),
		fix: () => ({ text: ' ' }), says: match => `${nameOf(match)} \u2192 space`,
	},
	{
		kind: 'invisible', title: 'Invisible characters', inCode: true,
		pattern: /[\u200b\u200c\u2060\ufeff]|(?<!\p{Extended_Pictographic}\ufe0f?)\u200d|\u200d(?!\p{Extended_Pictographic})/gu,
		fix: () => ({ text: '' }), says: match => `${nameOf(match)}: taken out`,
	},
	{
		kind: 'soft-hyphens', title: 'Soft hyphens (hidden hyphenation points)', inCode: true,
		pattern: /\u00ad/g, fix: () => ({ text: '' }), says: () => 'soft hyphen: taken out',
	},
	{
		kind: 'direction', title: 'Direction marks', inCode: true,
		pattern: /[\u200e\u200f\u061c\u202a-\u202e\u2066-\u2069]/g, fix: () => ({ text: '' }), says: match => `${nameOf(match)}: taken out`,
	},
	{
		kind: 'control', title: 'Control characters', inCode: true,
		pattern: /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u2028\u2029]/g,
		fix: match => (match === '\u2028' || match === '\u2029' ? { lineBreak: true }
			: match.charCodeAt(0) in CP1252 ? { text: CP1252[match.charCodeAt(0)] } : { text: '' }),
		says: match => (match === '\u2028' || match === '\u2029' ? `${nameOf(match)} \u2192 line break`
			: match.charCodeAt(0) in CP1252 ? `${codePoint(match)} (Windows-1252 for \u201c${CP1252[match.charCodeAt(0)]}\u201d) \u2192 ${CP1252[match.charCodeAt(0)]}`
			: `${codePoint(match)} control character: taken out`),
	},
	{
		kind: 'encoding', title: 'Garbled by the wrong encoding', inCode: true,
		pattern: /\ufffd|[\u00c2-\u00f4][\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc\u2013\u2014\u2018-\u201a\u201c-\u201e\u2020-\u2022\u2026\u2030\u2039\u203a\u20ac\u2122]{1,3}/g,
		skip: (text, index, match) => match !== '\ufffd' && !unmangle(match),
		fix: match => (match === '\ufffd' ? null : { text: unmangle(match) }),
		says: match => (match === '\ufffd' ? 'replacement character: what was here was lost (look at the original)' : `${match} \u2192 ${unmangle(match)}`),
	},
	{
		kind: 'private', title: 'Private-use characters (from symbol fonts)', inCode: true,
		pattern: /[\ue000-\uf8ff]/g, fix: () => null,
		says: match => `${codePoint(match)}: a symbol font's character, which can't be told from here (look at the original)`,
	},
	{
		kind: 'lookalikes', title: 'Look-alike letters', inCode: false,
		pattern: /[\ufb00-\ufb06]|[\uff01-\uff5e]+|[\p{L}\p{M}]+/gu,
		skip: (text, index, match) => !/^[\ufb00-\ufb06\uff01-\uff5e]/.test(match)
			&& !(/\p{Script=Latin}/u.test(match) && /[\p{Script=Cyrillic}\p{Script=Greek}]/u.test(match)),
		fix: match => {
			if (/^[\ufb00-\ufb06\uff01-\uff5e]/.test(match)) return { text: match.normalize('NFKC') }
			const latin = [...match].map(ch => (/[\p{Script=Cyrillic}\p{Script=Greek}]/u.test(ch) ? LATIN_LOOK[ch] : ch))
			return latin.every(Boolean) ? { text: latin.join('') } : null
		},
		says: match => {
			if (/^[\ufb00-\ufb06]/.test(match)) return `ligature \u201c${match}\u201d \u2192 ${match.normalize('NFKC')}`
			if (/^[\uff01-\uff5e]/.test(match)) return `full-width \u201c${match}\u201d \u2192 ${match.normalize('NFKC')}`
			const others = [...new Set([...match].filter(ch => /[\p{Script=Cyrillic}\p{Script=Greek}]/u.test(ch)))]
			const scripts = others.map(ch => `${/\p{Script=Cyrillic}/u.test(ch) ? 'Cyrillic' : 'Greek'} \u201c${ch}\u201d`).join(', ')
			const fixed = KINDS.at(-1).fix(match)
			return fixed ? `${scripts} in \u201c${match}\u201d \u2192 ${fixed.text}` : `${scripts} in \u201c${match}\u201d, a Latin word`
		},
	},
]

// The order the kinds are looked for in: garbled text first, since it may hold what would
// otherwise be taken for an odd space or a control character ("\u00c2" and a no-break space).
const SCAN_ORDER = ['encoding', 'control', 'edges', 'runs', 'spaces', 'invisible', 'soft-hyphens', 'direction', 'private', 'lookalikes']

// Each paragraph-like block's text, with the document position of each of its characters (a
// line break is "\n"; a footnote marker or other inline object is U+FFFC, which nothing matches).
export function blocks(doc) {
	const found = []
	doc.descendants((node, pos) => {
		if (!node.isTextblock) return true
		let text = ''
		const at = []
		node.forEach((child, offset) => {
			const start = pos + 1 + offset
			if (child.isText) {
				for (let i = 0; i < child.text.length; i++) at.push(start + i)
				text += child.text
			} else {
				at.push(start)
				text += child.type.name === 'hardBreak' ? '\n' : '\ufffc'
			}
		})
		found.push({ text, at, code: node.type.name === 'codeBlock' })
		return false
	})
	return found
}

// What there is to check in a document: [{ kind, from, to, match, before, after, fix, says }].
export function findCharacters(doc) {
	const findings = []
	for (const { text, at, code } of blocks(doc)) {
		const taken = new Array(text.length).fill(false) // (each character in one finding only, of the first kind that has it)
		for (const kind of SCAN_ORDER.map(name => KINDS.find(each => each.kind === name))) {
			if (code && !kind.inCode) continue
			for (const found of text.matchAll(kind.pattern)) {
				const match = found[0], start = found.index, end = start + match.length
				if (!match || kind.skip?.(text, start, match) || taken.slice(start, end).some(Boolean)) continue
				taken.fill(true, start, end)
				findings.push({
					kind: kind.kind, from: at[start], to: at[end - 1] + 1, match,
					before: text.slice(Math.max(0, start - 24), start), after: text.slice(end, end + 24),
					fix: kind.fix(match), says: kind.says(match),
				})
			}
		}
	}
	return findings.sort((a, b) => a.from - b.from)
}

// Make one fix, or several (in one edit, so one Undo takes them all back).
function applyFixes(findings) {
	const { state } = editor
	let tr = state.tr
	for (const finding of [...findings].sort((a, b) => b.from - a.from)) { // (from the end, so positions stay true)
		if (!finding.fix) continue
		if (finding.fix.lineBreak) {
			const inCode = state.doc.resolve(finding.from).parent.type.name === 'codeBlock'
			tr = inCode ? tr.insertText('\n', finding.from, finding.to) : tr.replaceWith(finding.from, finding.to, state.schema.nodes.hardBreak.create())
		} else if (finding.fix.text) {
			tr = tr.insertText(finding.fix.text, finding.from, finding.to)
		} else {
			tr = tr.delete(finding.from, finding.to)
		}
	}
	if (tr.docChanged) editor.view.dispatch(tr.scrollIntoView())
}

// ---- the list beside the page

let open = false
let waiting = null

export function showCharacters() {
	open = true
	$('problems-characters').hidden = false
	$('problems').hidden = false
	refreshCharacters(true)
}

export function closeCharacters() {
	open = false
	$('problems-characters').hidden = true
	updatePanel()
}

// After an RTF import: the list, if there is anything in it.
export function checkImported() {
	if (findCharacters(editor.state.doc).length) showCharacters()
}

// The panel shows while any of its sections has something in it (see problems.js for the others).
function updatePanel() {
	$('problems').hidden = [...$('problems').querySelectorAll(':scope > section')].every(section => section.hidden)
}

// Brought up to date after each change, a moment after (now, if asked).
export function refreshCharacters(now = false) {
	if (!open || !editor) return
	clearTimeout(waiting)
	if (now) fill()
	else waiting = setTimeout(fill, 150)
}

function fill() {
	const findings = findCharacters(editor.state.doc)
	const readOnly = document.body.classList.contains('viewing-version') // (an earlier version: only to read)
	$('characters-count').textContent = findings.length ? `(${findings.length})` : ''
	const groups = KINDS.map(kind => ({ kind, items: findings.filter(finding => finding.kind === kind.kind) })).filter(group => group.items.length)
	if (!groups.length) {
		$('characters-groups').replaceChildren(Object.assign(document.createElement('p'), {
			className: 'hint', textContent: 'Nothing to check: no unusual characters in this document.',
		}))
		return
	}
	$('characters-groups').replaceChildren(...groups.map(({ kind, items }) => {
		const group = document.createElement('div')
		group.className = 'characters-group'
		const heading = Object.assign(document.createElement('h3'), { textContent: `${kind.title} (${items.length}) ` })
		const fixable = items.filter(item => item.fix)
		if (fixable.length > 1 && !readOnly) {
			const all = Object.assign(document.createElement('button'), { type: 'button', textContent: 'Fix all', title: 'Fix every one of these, as one change' })
			all.addEventListener('click', () => applyFixes(findCharacters(editor.state.doc).filter(finding => finding.kind === kind.kind && finding.fix)))
			heading.append(all)
		}
		const list = document.createElement('ol')
		list.append(...items.map((item, index) => {
			const row = document.createElement('li')
			// positions are looked up afresh on click: the list can be a keystroke behind
			const current = () => findCharacters(editor.state.doc).filter(finding => finding.kind === kind.kind)[index]
			const go = Object.assign(document.createElement('button'), { type: 'button', className: 'problem-go', title: 'Go to it' })
			const context = document.createElement('strong')
			const mark = Object.assign(document.createElement('mark'), { textContent: [...item.match].map(shown).join(' ') })
			context.append(`${item.before.length === 24 ? '\u2026' : ''}${item.before.replace(/\n/g, ' ')}`, mark,
				`${item.after.replace(/\n/g, ' ')}${item.after.length === 24 ? '\u2026' : ''}`)
			go.append(context, Object.assign(document.createElement('span'), { textContent: item.says }))
			go.addEventListener('click', () => {
				const target = current()
				if (target) editor.chain().focus().setTextSelection({ from: target.from, to: target.to }).scrollIntoView().run()
			})
			row.append(go)
			if (item.fix && !readOnly) {
				const fix = Object.assign(document.createElement('button'), { type: 'button', textContent: 'Fix' })
				fix.addEventListener('click', () => {
					const target = current()
					if (target) applyFixes([target])
				})
				row.append(fix)
			}
			return row
		}))
		group.append(heading, list)
		return group
	}))
}
