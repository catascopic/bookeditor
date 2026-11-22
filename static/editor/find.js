import { Extension } from '@tiptap/core'
import { Plugin, PluginKey, TextSelection } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { $, editor, recall, remember, say } from './common.js'
import { blocks } from './characters.js'
import { curlQuotes } from './typing.js'

// ---------------------------------------------------------------- find and replace
//
// Find and replace (Tools menu, Ctrl+H), as in Google Docs: a box at the side of the page that
// stays open while you work in the text. Every match is marked in the document, the current one
// more strongly; Enter goes to the next, Shift+Enter to the one before. Replace changes the
// current match and goes on to the next; Replace all changes every one, as one edit (one Undo).
//
// Options, remembered in this browser:
// - Match case: "Rose" doesn't find "rose".
// - Use regular expressions: the Find text is a JavaScript regular expression, and the
//   replacement can use $1, $<name>, $& (the whole match) and $$ (a dollar sign).
// - Ignore diacritics: "cafe" finds "café", and "café" finds "cafe" (ø, ł, đ, ħ and ı count
//   as o, l, d, h and i too).
// Without regular expressions, a straight quote finds a curly one and a curly one a straight
// one, so "it's" finds "it’s". A straight quote in the replacement is curled as smart quotes
// would type it there (unless they are off, or it goes into code).
//
// A match is within one paragraph (or line of code, caption, footnote...), and never takes in a
// footnote's number. The browser's own Ctrl+F still works for finding alone.

const findKey = new PluginKey('find')

// the matches' highlights, drawn over the text; set from here, and moved along with edits until
// the matches are found again
export const FindHighlights = Extension.create({
	name: 'findHighlights',
	addProseMirrorPlugins() {
		return [new Plugin({
			key: findKey,
			state: {
				init: () => DecorationSet.empty,
				apply: (tr, set) => tr.getMeta(findKey) ?? set.map(tr.mapping, tr.doc),
			},
			props: { decorations: state => findKey.getState(state) },
		})]
	},
})

// ---- matching

// letters that carry a mark without being one letter plus a combining mark
const FOLD_EXTRA = { ø: 'o', Ø: 'O', ł: 'l', Ł: 'L', đ: 'd', Đ: 'D', ħ: 'h', Ħ: 'H', ı: 'i' }
const foldChar = ch => FOLD_EXTRA[ch] ?? ch.normalize('NFD').replace(/\p{M}/gu, '')
const fold = text => [...text].map(foldChar).join('')

// A text without its diacritics, and for each of its characters (code units) where in the
// original it came from: { text, start, end }, so that original.slice(start[i], end[j - 1]) is
// what folded.slice(i, j) was (and a match also takes any marks that fold to nothing after it).
function folded(text) {
	let out = ''
	const start = [], end = []
	for (let i = 0; i < text.length;) {
		const ch = String.fromCodePoint(text.codePointAt(i))
		const plain = foldChar(ch)
		for (let k = 0; k < plain.length; k++) { start.push(i); end.push(i + ch.length) }
		out += plain
		i += ch.length
	}
	return { text: out, start, end }
}

// The regular expression for what is asked for (an error if the Find text is not one).
function pattern({ find, matchCase, regex, diacritics }) {
	let source = diacritics ? fold(find) : find
	if (!regex) {
		source = source.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')
			.replace(/['‘’]/g, "['‘’]").replace(/["“”]/g, '["“”]')
	}
	return new RegExp(source, `gud${matchCase ? '' : 'i'}`)
}

// Every match in a document: [{ from, to, code, groups, named, before, after }], with each
// group's text (as in the document, diacritics and all) for the replacement to use.
export function findMatches(doc, query) {
	const re = pattern(query)
	const matches = []
	for (const { text, at, code } of blocks(doc)) {
		const map = query.diacritics ? folded(text) : null
		const original = ([i, j]) => {
			if (!map) return [i, j]
			if (j === i) return [map.start[i] ?? text.length, map.start[i] ?? text.length]
			let stop = map.end[j - 1]
			while (stop < text.length && !foldChar(String.fromCodePoint(text.codePointAt(stop)))) stop++ // (a lone combining mark)
			return [map.start[i], stop]
		}
		for (const found of (map ? map.text : text).matchAll(re)) {
			if (!found[0]) continue
			const [start, end] = original(found.indices[0])
			const slice = pair => (pair ? text.slice(...original(pair)) : undefined)
			if (text.slice(start, end).includes('￼')) continue // (a footnote's number, or another object in the text)
			matches.push({
				from: at[start], to: at[end - 1] + 1, code,
				groups: found.indices.map(slice),
				named: found.indices.groups && Object.fromEntries(Object.entries(found.indices.groups).map(([name, pair]) => [name, slice(pair)])),
				before: text.slice(0, start), after: text.slice(end),
			})
		}
	}
	return matches
}

// What a match is replaced with: the text as given, or with a regular expression, the text with
// its $ references filled in from the match.
function replacementFor(match, query) {
	if (!query.regex) return query.replace
	return query.replace.replace(/\$(\$|&|`|'|\d{1,2}|<([^>]*)>)/g, (all, what, name) => {
		if (what === '$') return '$'
		if (what === '&') return match.groups[0]
		if (what === '`') return match.before
		if (what === "'") return match.after
		if (name !== undefined) return match.named ? match.named[name] ?? '' : all
		const count = match.groups.length
		if (Number(what) >= 1 && Number(what) < count) return match.groups[Number(what)] ?? ''
		if (what.length === 2 && Number(what[0]) >= 1 && Number(what[0]) < count) return (match.groups[Number(what[0])] ?? '') + what[1]
		return all
	})
}

// The edit that replaces one match, made on tr (which may already hold later ones).
function replaceIn(tr, match, query) {
	const inCode = match.code || tr.doc.resolve(match.from).marks().some(mark => mark.type.spec.code)
	let text = replacementFor(match, query)
	if (!inCode) text = curlQuotes(text, match.before.slice(-1))
	return text ? tr.insertText(text, match.from, match.to) : tr.delete(match.from, match.to)
}

// ---- the box

let open = false
let matches = []
let current = -1 // the one the box is on, if any
let at = 0 // where it is (or where to look from), moved along with edits
let waiting = null
let error = null // why the Find text is not a regular expression, if it isn't

const OPTIONS = { matchCase: 'find-case', regex: 'find-regex', diacritics: 'find-diacritics' }

function query() {
	const options = Object.fromEntries(Object.entries(OPTIONS).map(([name, id]) => [name, $(id).checked]))
	return { find: $('find-text').value, replace: $('replace-text').value, ...options }
}

const readOnly = () => document.body.classList.contains('viewing-version') // (an earlier version: only to read)

export function openFind() {
	if (!editor) return
	const { state } = editor
	const { from, to, empty } = state.selection
	// selected text in one paragraph, of a sensible length, is what to look for
	if (!empty && state.doc.resolve(from).sameParent(state.doc.resolve(to)) && to - from < 200) {
		const selected = state.doc.textBetween(from, to, null, '￼')
		if (selected.trim() && !selected.includes('￼')) {
			$('find-text').value = $('find-regex').checked ? selected.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&') : selected
		}
	}
	at = from
	if (!open) {
		open = true
		$('find-dialog').show()
	}
	$('find-text').focus()
	$('find-text').select()
	search(true)
}

export function closeFind() {
	if (!open) return
	open = false
	clearTimeout(waiting)
	$('find-dialog').close()
	if (!editor) return
	editor.view.dispatch(editor.state.tr.setMeta(findKey, DecorationSet.empty))
	editor.view.focus() // (on the current match, which is the selection)
}

// After each edit, the matches found again, a moment after; and for a newly opened document, at once.
export function refreshFind(transaction = null) {
	if (!open || !editor) return
	if (transaction) {
		if (!transaction.docChanged) return
		at = transaction.mapping.map(at)
		clearTimeout(waiting)
		waiting = setTimeout(() => search(false), 150)
	} else {
		at = 0
		search(false)
	}
}

// The matches found afresh, the current one the first at or after where the box is.
// show: also select it and bring it into view.
function search(show) {
	clearTimeout(waiting)
	matches = []
	current = -1
	const asked = query()
	error = null
	if (asked.find) {
		try {
			matches = findMatches(editor.state.doc, asked)
		} catch (problem) {
			error = problem.message.replace(/^Invalid regular expression: \/.*\/[a-z]*: /, '') // ("Unterminated group")
		}
	}
	if (matches.length) {
		current = matches.findIndex(match => match.to > at)
		if (current < 0) current = 0
	}
	draw(show)
}

// The highlights and the count, and the current match selected (and shown) if asked.
function draw(show) {
	const decorations = matches.map((match, index) =>
		Decoration.inline(match.from, match.to, { class: index === current ? 'find-match current' : 'find-match' }))
	let tr = editor.state.tr.setMeta(findKey, DecorationSet.create(editor.state.doc, decorations)).setMeta('addToHistory', false)
	const match = matches[current]
	if (show && match) tr = tr.setSelection(TextSelection.create(tr.doc, match.from, match.to))
	editor.view.dispatch(tr)
	if (show && match) bringIntoView(match.from)

	$('find-count').textContent = error ? `Not a regular expression: ${error}`
		: !$('find-text').value ? '' : matches.length ? `${current + 1} of ${matches.length}` : 'No results'
	$('find-count').classList.toggle('error', Boolean(error))
	const none = !matches.length
	$('find-next').disabled = $('find-prev').disabled = none
	$('replace-one').disabled = $('replace-all').disabled = none || readOnly()
}

// The page scrolled so a match is well in view, out from under the box.
function bringIntoView(pos) {
	const page = document.querySelector('main')
	const { top, bottom } = editor.view.coordsAtPos(pos)
	const area = page.getBoundingClientRect()
	const box = $('find-dialog').getBoundingClientRect()
	if (top > area.top + 40 && bottom < area.bottom - 40 && (bottom < box.top - 8 || top > box.bottom + 8)) return
	page.scrollBy(0, top - (box.bottom + 60))
}

// To the next match (or the one before), from the one the box is on; or from the cursor, if the
// text has been clicked in since.
function step(direction) {
	if (!matches.length) return
	const { from, to } = editor.state.selection
	const on = matches[current]
	if (!on || on.from !== from || on.to !== to) {
		current = direction > 0 ? matches.findIndex(match => match.from >= from) : matches.findLastIndex(match => match.to <= from)
		if (current < 0) current = direction > 0 ? 0 : matches.length - 1
	} else {
		current = (current + direction + matches.length) % matches.length
	}
	at = matches[current].from
	draw(true)
}

function replaceOne() {
	if (readOnly() || !matches.length) return
	const { from, to } = editor.state.selection
	const match = matches[current]
	if (!match || match.from !== from || match.to !== to) return step(1) // (first, to the match it would replace)
	const tr = replaceIn(editor.state.tr, match, query())
	at = tr.mapping.map(match.to)
	editor.view.dispatch(tr.scrollIntoView())
	search(true)
}

function replaceAll() {
	if (readOnly() || !matches.length) return
	const asked = query()
	const all = findMatches(editor.state.doc, asked)
	let tr = editor.state.tr
	for (const match of [...all].reverse()) tr = replaceIn(tr, match, asked) // (from the end, so positions stay true)
	if (tr.docChanged) editor.view.dispatch(tr)
	at = 0
	search(false)
	say(`Replaced ${all.length} ${all.length === 1 ? 'match' : 'matches'}.`)
}

// ---- wiring

for (const [name, id] of Object.entries(OPTIONS)) {
	$(id).checked = recall(`find.${name}`) === 'on'
	$(id).addEventListener('change', () => {
		remember(`find.${name}`, $(id).checked ? 'on' : 'off')
		search(true)
	})
}
$('find-text').addEventListener('input', () => search(true))
$('replace-text').addEventListener('input', () => draw(false))
$('find-next').addEventListener('click', () => step(1))
$('find-prev').addEventListener('click', () => step(-1))
$('replace-one').addEventListener('click', replaceOne)
$('replace-all').addEventListener('click', replaceAll)
$('find-close').addEventListener('click', closeFind)
$('find-dialog').addEventListener('keydown', event => {
	if (event.key === 'Escape') {
		event.preventDefault()
		closeFind()
	} else if (event.key === 'Enter' && event.target.matches('input[type=text]')) {
		event.preventDefault() // (not the form's own Enter, which would close the box)
		step(event.shiftKey ? -1 : 1)
	}
})
