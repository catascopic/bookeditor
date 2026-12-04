import { Extension, InputRule, nodeInputRule } from '@tiptap/core'
import { HorizontalRule } from '@tiptap/extension-horizontal-rule'
import { Plugin, PluginKey, TextSelection } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { $, editor, recall, remember, say } from './common.js'

// ---------------------------------------------------------------- typing shortcuts

// A dinkus is typed as *** alone on a line of body text (--- is an em dash, below). Not in
// a journal, message or footnote, which can't hold one.
export const Dinkus = HorizontalRule.extend({
	addInputRules() {
		const rule = nodeInputRule({ find: /^\*\*\*$/, type: this.type })
		const insert = rule.handler
		rule.handler = props => {
			const $start = props.state.doc.resolve(props.range.from)
			return $start.depth === 1 && $start.parent.type.name === 'paragraph' ? insert(props) : null
		}
		return [rule]
	},
})

// -- becomes an en dash and --- an em dash, as in Google Docs: once the next character is
// typed, which is what lets --- get past --. Backspace straight afterwards puts the hyphens
// back. (TipTap leaves code blocks and inline code alone.)
const dashes = new InputRule({
	find: /(?<!-)(-{2,3})([^-])$/,
	handler: ({ state, range, match }) => {
		state.tr.insertText((match[1].length === 2 ? '\u2013' : '\u2014') + match[2], range.from, range.to)
	},
})

// A word that starts with one letter or digit and a hyphen (T-junction, X-ray, e-book, 3-D)
// is never broken at that hyphen: a line ending in "T-" reads badly. On screen, the first
// three characters ("T-j") are marked to stay on one line (.keep-together in app.css); the
// text itself is unchanged. The exports make that hyphen non-breaking (bookdoc/typography.py).
const SHORT_PREFIX_HYPHEN = /(?<![\p{L}\p{N}-])[\p{L}\p{N}]-(?=[\p{L}\p{N}])/gu
const keepTogetherKey = new PluginKey('keepTogether')

function keepTogetherDecorations(doc) {
	const decorations = []
	doc.descendants((node, pos) => {
		if (!node.isTextblock) return true
		if (!node.type.spec.code) {
			// one character per position: footnote markers and line breaks are one each
			const text = node.textBetween(0, node.content.size, null, '\ufffc')
			for (const match of text.matchAll(SHORT_PREFIX_HYPHEN)) {
				const from = pos + 1 + match.index
				decorations.push(Decoration.inline(from, from + 3, { class: 'keep-together' }))
			}
		}
		return false
	})
	return DecorationSet.create(doc, decorations)
}

export const KeepTogether = Extension.create({
	name: 'keepTogether',
	addProseMirrorPlugins: () => [new Plugin({
		key: keepTogetherKey,
		state: {
			init: (config, state) => keepTogetherDecorations(state.doc),
			apply: (tr, decorations) => tr.docChanged ? keepTogetherDecorations(tr.doc) : decorations,
		},
		props: { decorations: state => keepTogetherKey.getState(state) },
	})],
})

export const Typing = Extension.create({
	name: 'typing',
	priority: 1000, // ahead of TipTap's own Backspace
	addInputRules: () => [dashes],
	addKeyboardShortcuts: () => ({
		'Mod-Shift-"': toggleSmartQuotes,
		"Mod-Shift-'": toggleSmartQuotes, // the same keys, as some keyboards report them
		Backspace: deleteSpacedQuote,
		'Mod-Shift-u': () => changeCase('upper'),
		'Mod-Shift-l': () => changeCase('lower'),
	}),
})

// UPPERCASE and lowercase (Tools menu, Ctrl+Shift+U and Ctrl+Shift+L): the selected text, or
// the word the cursor is in. Bold, italic and the rest stay as they were, and the text stays
// selected, so the other key undoes it. One step to undo.
export function changeCase(to) {
	const { state, view } = editor
	let { from, to: end, empty, $from } = state.selection
	if (empty) {
		if (!$from.parent.isTextblock) return true
		const text = $from.parent.textBetween(0, $from.parent.content.size, null, '\ufffc')
		const at = $from.parentOffset, isWord = /[\p{L}\p{N}'\u2019]/u
		let start = at, stop = at
		while (start > 0 && isWord.test(text[start - 1])) start--
		while (stop < text.length && isWord.test(text[stop])) stop++
		if (start === stop) return true
		from = $from.start() + start
		end = $from.start() + stop
	}
	const tr = state.tr
	state.doc.nodesBetween(from, end, (node, pos) => {
		if (!node.isText) return true
		const start = Math.max(from, pos), stop = Math.min(end, pos + node.nodeSize)
		const text = node.text.slice(start - pos, stop - pos)
		const changed = to === 'upper' ? text.toUpperCase() : text.toLowerCase()
		if (changed !== text) {
			tr.replaceWith(tr.mapping.map(start, -1), tr.mapping.map(stop, 1), state.schema.text(changed, node.marks))
		}
		return false
	})
	if (!tr.docChanged) return true
	if (!empty) tr.setSelection(TextSelection.create(tr.doc, tr.mapping.map(from, -1), tr.mapping.map(end, 1)))
	view.dispatch(tr.scrollIntoView())
	view.focus()
	return true
}

// Smart quotes: a typed " or ' becomes a curly one. It opens at the start of a line, after a
// space or an opening bracket, and after an opening quote of the other kind (“‘ for a quote
// within a quote). Anywhere else it closes, or is an apostrophe: after a letter or
// punctuation, after a dash (“What the f—”), and after an opening quote of its own kind, so
// that typing "" gives “” as in Google Docs (delete the first to get a lone ”).
// Ctrl+Shift+" turns them on and off, remembered in this browser. Not in code.
//
// This is not one of TipTap's input rules, as the dashes are: those can be taken back with
// Backspace, and a curly quote should delete like any other character. It is run from the
// editor's handleTextInput, which is asked before TipTap's input rules are.
let smartQuotes = recall('smartQuotes') !== 'off'
const OPENS_AFTER = { '"': /^$|[\s([{\u2018]$/, "'": /^$|[\s([{\u201c]$/ }
const DASH_BEFORE = /(?<!-)-{2,3}$/ // a quote straight after -- or --- also makes the dash

export function typeQuote(view, from, to, text) {
	if (!smartQuotes || (text !== '"' && text !== "'")) return false
	const { state } = view
	const $from = state.doc.resolve(from)
	const isCode = mark => mark.type.spec.code
	if ($from.parent.type.spec.code || (state.storedMarks || $from.marks()).some(isCode)) return false
	// the few characters before; a line break counts as a space, a footnote marker as a letter
	let before = $from.parent.textBetween(Math.max(0, $from.parentOffset - 4), $from.parentOffset, null,
		leaf => leaf.type.name === 'hardBreak' ? '\n' : 'x')
	let insert = ''
	const hyphens = from === to && before.match(DASH_BEFORE)?.[0]
	if (hyphens) {
		insert = before = hyphens.length === 2 ? '\u2013' : '\u2014'
		from -= hyphens.length
	}
	const last = before.slice(-1)
	const opening = OPENS_AFTER[text].test(last)
	// Straight after a quote of the other kind (\u201c\u2018 or \u2019\u201d), a thin space first, so the two don't
	// run together. A no-break one, so a line can't end between them.
	if (last && (text === '"' ? OTHER_QUOTES.single : OTHER_QUOTES.double).includes(last)) insert += THIN_SPACE
	insert += text === '"' ? (opening ? '\u201c' : '\u201d') : (opening ? '\u2018' : '\u2019')
	view.dispatch(state.tr.insertText(insert, from, to))
	return true
}

// The same quotes, for text put in all at once (Find and replace's replacement): each straight
// quote in it curled as it would be typed there, after the text before it. As it is, with smart
// quotes off.
export function curlQuotes(text, before = '') {
	if (!smartQuotes || !/["']/.test(text)) return text
	let out = ''
	for (const ch of text) {
		const last = (before + out).slice(-1)
		out += ch === '"' ? (OPENS_AFTER['"'].test(last) ? '\u201c' : '\u201d')
			: ch === "'" ? (OPENS_AFTER["'"].test(last) ? '\u2018' : '\u2019')
			: ch
	}
	return out
}

const THIN_SPACE = '\u202f' // narrow no-break space
const OTHER_QUOTES = { single: '\u2018\u2019', double: '\u201c\u201d' }

// Backspace on a quote that has one of those thin spaces before it takes the space too,
// rather than leave an invisible one behind.
function deleteSpacedQuote() {
	const { selection } = editor.state
	const { $from } = selection
	if (!selection.empty || !$from.parent.isTextblock || $from.parentOffset < 3) return false
	const before = $from.parent.textBetween($from.parentOffset - 3, $from.parentOffset, null, '\ufffc')
	if (!/^[\u201c\u201d\u2018\u2019]\u202f[\u201c\u201d\u2018\u2019]$/.test(before)) return false
	return editor.commands.deleteRange({ from: $from.pos - 2, to: $from.pos })
}

// Spellcheck (Tools menu): the browser's own, on or off for the text. Remembered in this browser.
let spellcheck = recall('spellcheck') !== 'off'

export function applySpellcheck() {
	editor?.view.dom.setAttribute('spellcheck', String(spellcheck))
	$('spellcheck-item').setAttribute('aria-checked', String(spellcheck))
}

export function toggleSpellcheck() {
	spellcheck = !spellcheck
	remember('spellcheck', spellcheck ? 'on' : 'off')
	applySpellcheck()
	redrawText()
	say(spellcheck ? 'Spellcheck on' : 'Spellcheck off')
}

// Chrome keeps the red underlines on text it has already checked when spellcheck goes off
// (and doesn't check text it passed over once it comes back on) until that text is drawn
// again. ProseMirror redraws the whole document when given a new set of node views, so it is
// given copies of the ones it has, which do just the same. Content, selection and Undo stay.
function redrawText() {
	if (!editor) return
	const views = editor.view.props.nodeViews || {}
	editor.view.setProps({
		nodeViews: Object.fromEntries(Object.entries(views).map(([name, make]) => [name, (...args) => make(...args)])),
	})
}

export function toggleSmartQuotes() {
	smartQuotes = !smartQuotes
	remember('smartQuotes', smartQuotes ? 'on' : 'off')
	showSmartQuotes()
	say(smartQuotes ? 'Smart quotes on' : 'Smart quotes off: quotes stay straight')
	return true
}

export function showSmartQuotes() {
	$('smart-quotes').textContent = smartQuotes ? '\u201cSmart quotes\u201d on' : '"Smart quotes" off'
	$('smart-quotes').classList.toggle('off', !smartQuotes)
	$('smart-quotes-item').setAttribute('aria-checked', String(smartQuotes)) // in the Tools menu
}
