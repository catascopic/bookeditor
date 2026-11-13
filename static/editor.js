import { Editor, Extension, InputRule, Node, nodeInputRule } from '@tiptap/core'
import { HorizontalRule } from '@tiptap/extension-horizontal-rule'
import { StarterKit } from '@tiptap/starter-kit'
import { Plugin, PluginKey, Selection, TextSelection } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'

// ---------------------------------------------------------------- custom block types
//
// Built-in TipTap pieces cover: paragraph (body), heading 1/2 (chapter/section),
// horizontal rule (dinkus), code block, bold, italic, inline code.
// Journal entries, quoted emails, pictures and footnotes are defined here.

const Journal = Node.create({
	name: 'journal',
	group: 'block',
	content: 'paragraph+',
	defining: true,
	parseHTML: () => [{ tag: 'div.journal' }],
	renderHTML: () => ['div', { class: 'journal' }, 0],
})

// From/To are single lines of plain text. Enter or Tab moves to the next part of the email.
function emailField(name, cssClass) {
	return Node.create({
		name,
		content: 'text*',
		marks: '',
		defining: true,
		isolating: true,
		parseHTML: () => [{ tag: `div.${cssClass}` }],
		renderHTML: () => ['div', { class: cssClass }, 0],
		addKeyboardShortcuts() {
			const next = () => {
				const { $from } = this.editor.state.selection
				if ($from.parent.type.name !== name) return false
				return this.editor.commands.setTextSelection($from.after() + 1)
			}
			// Left and right arrows past the end of From or To go to the start of the next part.
			// (Up and down are left to the browser: From and To are on one line, so they move
			// to the line above or below the band.)
			const forward = () => {
				const { selection } = this.editor.state
				const { $from } = selection
				if (!selection.empty || $from.parent.type.name !== name) return false
				if ($from.parentOffset < $from.parent.content.size) return false
				return this.editor.commands.setTextSelection($from.after() + 1)
			}
			const back = () => {
				const { selection } = this.editor.state
				const { $from } = selection
				if (!selection.empty || $from.parent.type.name !== name || $from.parentOffset > 0) return false
				if ($from.index($from.depth - 1) === 0) return false // the top of the email: leave it as it is
				return this.editor.commands.setTextSelection($from.before() - 1)
			}
			return {
				Enter: next,
				Tab: next,
				ArrowRight: forward,
				ArrowLeft: back,
			}
		},
	})
}

const Email = Node.create({
	name: 'email',
	group: 'block',
	content: 'emailFrom emailTo paragraph+',
	defining: true,
	parseHTML: () => [{ tag: 'div.email' }],
	renderHTML: () => ['div', { class: 'email' }, 0],
	addKeyboardShortcuts() {
		return {
			// Backspace at the very start of From, To or the first body paragraph would otherwise
			// try to merge the pieces of the email together, so it does nothing there. The one
			// exception: when the body is empty, Backspace at its start deletes the whole email,
			// as it does for a journal entry or code block. From and To don't count as body.
			Backspace: () => {
				const { selection } = this.editor.state
				const { $from } = selection
				if (!selection.empty || $from.parentOffset > 0 || $from.depth < 2) return false
				const email = $from.node($from.depth - 1)
				if (email.type.name !== 'email' || $from.index($from.depth - 1) > 2) return false
				let bodyEmpty = true
				email.forEach((child, _offset, index) => { if (index >= 2 && child.textContent !== '') bodyEmpty = false })
				if (bodyEmpty && $from.index($from.depth - 1) === 2) {
					const pos = $from.before($from.depth - 1)
					return this.editor.commands.command(({ tr }) => {
						tr.replaceWith(pos, pos + email.nodeSize, this.editor.schema.nodes.paragraph.create())
						tr.setSelection(TextSelection.create(tr.doc, pos + 1))
						return true
					})
				}
				return true
			},
		}
	},
})

// ---------------------------------------------------------------- typing shortcuts

// A dinkus is typed as *** alone on a line of body text (--- is an em dash, below). Not in
// a journal, email or footnote, which can't hold one.
const Dinkus = HorizontalRule.extend({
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
// text itself is unchanged. The RTF export makes that hyphen non-breaking (bookdoc.py).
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

const KeepTogether = Extension.create({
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

const Typing = Extension.create({
	name: 'typing',
	priority: 1000, // ahead of TipTap's own Backspace
	addInputRules: () => [dashes],
	addKeyboardShortcuts: () => ({
		'Mod-Shift-"': toggleSmartQuotes,
		"Mod-Shift-'": toggleSmartQuotes, // the same keys, as some keyboards report them
		Backspace: deleteSpacedQuote,
	}),
})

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

function typeQuote(view, from, to, text) {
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

function applySpellcheck() {
	editor?.view.dom.setAttribute('spellcheck', String(spellcheck))
	$('spellcheck-item').setAttribute('aria-checked', String(spellcheck))
}

function toggleSpellcheck() {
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

function toggleSmartQuotes() {
	smartQuotes = !smartQuotes
	remember('smartQuotes', smartQuotes ? 'on' : 'off')
	showSmartQuotes()
	say(smartQuotes ? 'Smart quotes on' : 'Smart quotes off: quotes stay straight')
	return true
}

function showSmartQuotes() {
	$('smart-quotes').textContent = smartQuotes ? '\u201cSmart quotes\u201d on' : '"Smart quotes" off'
	$('smart-quotes').classList.toggle('off', !smartQuotes)
	$('smart-quotes-item').setAttribute('aria-checked', String(smartQuotes)) // in the Tools menu
}

// Each picture's proportions (width over height) by its src, learnt as it loads: a row whose
// pictures have no widths of their own makes them all one height by these.
const pictureRatios = new Map()
const learnRatio = image => {
	if (image.naturalHeight) pictureRatios.set(image.getAttribute('src'), image.naturalWidth / image.naturalHeight)
}

// Lays out a row of pictures by the rule of bookdoc.row_widths. If every picture has its own
// width, those, the row as wide as they are with the gaps between them (and if that would
// overflow the column, max-width shrinks them all in proportion). Otherwise all one height,
// filling the column (or the row's own width, from files of an earlier version). Each
// picture's share is a column of the row's grid: picture above, caption below.
function layOutRow(dom, node) {
	const widths = [], ratios = []
	node.forEach(figure => {
		widths.push(figure.attrs.width)
		ratios.push(pictureRatios.get(figure.attrs.src) || 1)
	})
	const own = widths.every(Boolean)
	dom.style.gridTemplateColumns = (own ? widths : ratios).map(share => `minmax(0, ${share}fr)`).join(' ')
	const total = own ? widths.reduce((sum, width) => sum + width, 0) : null
	dom.style.width = own ? `calc(${Math.round(total * 1000) / 1000}in + ${widths.length - 1} * var(--row-gap))`
		: node.attrs.width ? `${node.attrs.width}in` : ''
}

// Gives each picture in the row at pos its width in inches (null for all: all one height,
// filling the column), as one change.
function setRowWidths(pos, widths) {
	const row = editor.state.doc.nodeAt(pos)
	const tr = editor.state.tr
	row.forEach((figure, offset, index) => {
		const width = widths ? Math.round(widths[index] * 100) / 100 : null
		tr.setNodeMarkup(pos + 1 + offset, null, { ...figure.attrs, width })
	})
	tr.setNodeMarkup(pos, null, { ...row.attrs, width: null })
	editor.view.dispatch(tr)
}

// The width of the text column, in CSS pixels.
function columnPixels() {
	const look = getComputedStyle(editor.view.dom)
	return editor.view.dom.clientWidth - parseFloat(look.paddingLeft) - parseFloat(look.paddingRight)
}

// Pictures side by side: a row of pictures, each with its own caption and width, their bottoms
// and captions lined up (div.figure-row in bookdoc.to_css; layOutRow). A row of one picture is
// just that picture, so a row left with one (or none) is tidied away.
const FigureRow = Node.create({
	name: 'figureRow',
	group: 'block',
	content: 'figure+',
	isolating: true,
	selectable: false,
	// width: inches for the whole row, from files of an earlier version; null to fill the column
	// (not the layout written on save, with grid-template-columns: that is worked out afresh)
	addAttributes: () => ({ width: {
		default: null,
		parseHTML: element => (!element.style.gridTemplateColumns && parseFloat(/^([\d.]+)in$/.exec(element.style.width)?.[1])) || null,
		renderHTML: () => ({}),
	} }),
	parseHTML: () => [{ tag: 'div.figure-row' }],
	renderHTML: ({ node }) => ['div', { class: 'figure-row', style: node.attrs.width ? `width: ${node.attrs.width}in` : null }, 0],
	// A view of its own, which lays the row out as its pictures load and change, and leaves alone
	// the layout a picture's handle sets while dragging (see Figure): ProseMirror would otherwise
	// redraw the row as it was as the mouse moves.
	addNodeView() {
		return ({ node }) => {
			const dom = Object.assign(document.createElement('div'), { className: 'figure-row' })
			let current = node
			layOutRow(dom, node)
			// (a picture's load doesn't bubble, so it is caught on the way down)
			dom.addEventListener('load', event => {
				if (event.target.tagName !== 'IMG') return
				learnRatio(event.target)
				layOutRow(dom, current)
			}, true)
			return {
				dom,
				contentDOM: dom,
				update: next => {
					if (next.type.name !== 'figureRow') return false
					current = next
					layOutRow(dom, next)
					return true
				},
				ignoreMutation: mutation => mutation.type === 'attributes' && mutation.target === dom,
			}
		}
	},
	addProseMirrorPlugins() {
		return [new Plugin({
			appendTransaction: (transactions, oldState, state) => {
				if (!transactions.some(tr => tr.docChanged)) return null
				const tr = state.tr
				state.doc.forEach((node, offset) => {
					if (node.type.name !== 'figureRow' || node.childCount > 1) return
					const from = tr.mapping.map(offset), to = tr.mapping.map(offset + node.nodeSize)
					tr.replaceWith(from, to, node.firstChild ? node.firstChild : state.schema.nodes.paragraph.create())
				})
				return tr.docChanged ? tr : null
			},
		})]
	},
})

// ---------------------------------------------------------------- footnotes
//
// A footnote is a marker in the text (footnoteRef) and a note in the Footnotes section
// (footnotes, one footnote per marker), which always comes last. The two share an id that
// is never shown. Nobody types numbers: after every change, tidyFootnotes numbers the
// markers in reading order, puts the notes in the same order, adds an empty note for a new
// marker and drops the note of a marker that has gone. A dropped note's text is kept for
// the rest of the session, so cutting a marker and pasting it elsewhere brings its note
// along. Clicking a marker goes to its note; clicking a note's number goes back.

const newFootnoteId = () => Math.random().toString(36).slice(2, 10)
const idAfter = (prefix, value) => (value?.startsWith(prefix) && value.slice(prefix.length)) || null
// The id and number are written into the HTML by renderHTML itself, not as attributes of their own.
const footnoteAttributes = idOf => ({
	id: { default: null, parseHTML: idOf, renderHTML: () => ({}) },
	number: { default: null, parseHTML: () => null, renderHTML: () => ({}) },
})

const FootnoteRef = Node.create({
	name: 'footnoteRef',
	group: 'inline',
	inline: true,
	atom: true,
	addAttributes: () => footnoteAttributes(element => idAfter('fnref-', element.querySelector('a')?.id)),
	parseHTML: () => [{ tag: 'sup.fnref' }],
	renderHTML: ({ node }) => ['sup', { class: 'fnref' },
		['a', { id: `fnref-${node.attrs.id}`, href: `#fn-${node.attrs.id}` }, String(node.attrs.number ?? '?')]],
	renderText: () => '', // the numbers aren't words
})

const Footnote = Node.create({
	name: 'footnote',
	content: 'paragraph+',
	defining: true,
	isolating: true,
	addAttributes: () => footnoteAttributes(element => idAfter('fn-', element.id)),
	// .footnote-text is a <div> of paragraphs (in older files, a <span> holding a note of one)
	parseHTML: () => [{ tag: 'div.footnote', contentElement: '.footnote-text' }],
	renderHTML: ({ node }) => ['div', { class: 'footnote', id: `fn-${node.attrs.id}` },
		['a', { class: 'fnback', href: `#fnref-${node.attrs.id}` }, String(node.attrs.number ?? '?')],
		['div', { class: 'footnote-text' }, 0]],
	// In the editor the number sits outside the editable text.
	addNodeView() {
		return ({ node }) => {
			const dom = Object.assign(document.createElement('div'), { className: 'footnote' })
			const back = Object.assign(document.createElement('a'), {
				className: 'fnback', contentEditable: 'false', title: 'Back to this footnote in the text' })
			const text = Object.assign(document.createElement('div'), { className: 'footnote-text' })
			dom.append(back, text)
			const show = note => {
				dom.dataset.id = note.attrs.id
				back.textContent = note.attrs.number ?? '?'
			}
			show(node)
			return {
				dom, contentDOM: text,
				update: note => note.type.name === 'footnote' && (show(note), true),
				// the highlight after a jump changes the frame's class: that is not an edit to redraw for
				ignoreMutation: m => back.contains(m.target) || (m.type === 'attributes' && m.target === dom),
			}
		}
	},
	// A note holds paragraphs: Enter starts another (Ctrl+Enter goes back to the text: see
	// StyleShortcuts). A note is never split in two or joined to its neighbours; to remove
	// one, remove its marker.
	addKeyboardShortcuts() {
		const editor = this.editor
		const here = () => {
			const { selection } = editor.state
			const at = selection.empty && noteAround(selection.$from)
			return at && { ...at, $from: selection.$from }
		}
		return {
			Enter: () => !!noteAround(editor.state.selection.$from) && editor.commands.splitBlock(),
			Backspace: () => {
				const at = here()
				if (!at || at.$from.parentOffset > 0 || at.$from.index(at.depth) > 0) return false
				// the start of the note: an empty first paragraph goes if there are more; otherwise nothing
				const { $from } = at
				if ($from.parent.content.size || at.node.childCount < 2) return true
				const start = $from.before()
				return editor.commands.command(({ tr }) => {
					tr.delete(start, start + $from.parent.nodeSize)
					tr.setSelection(TextSelection.create(tr.doc, start + 1))
					return true
				})
			},
			Delete: () => {
				const at = here()
				return !!at && at.$from.parentOffset === at.$from.parent.content.size
					&& at.$from.index(at.depth) === at.node.childCount - 1
			},
		}
	},
})

const Footnotes = Node.create({
	name: 'footnotes',
	group: 'block',
	content: 'footnote+',
	isolating: true,
	selectable: false,
	parseHTML: () => [{ tag: 'div.footnotes' }],
	renderHTML: () => ['div', { class: 'footnotes' }, 0],
})

const footnotesKey = new PluginKey('footnotes')

const FootnoteKeeper = Extension.create({
	name: 'footnoteKeeper',
	addProseMirrorPlugins() {
		const removed = new Map() // id -> text of a note whose marker went, in case the marker comes back
		return [new Plugin({
			key: footnotesKey,
			appendTransaction: (transactions, oldState, state) => {
				if (!transactions.some(tr => tr.docChanged || tr.getMeta(footnotesKey))) return null
				const tr = tidyFootnotes(state, removed)
				if (tr && transactions.some(t => t.getMeta('addToHistory') === false)) tr.setMeta('addToHistory', false)
				return tr
			},
		})]
	},
})

// The transaction that puts the footnotes right (see above), or null if they already are.
function tidyFootnotes(state, removed) {
	const { doc, tr } = state
	const { footnoteRef, footnote, footnotes, paragraph } = state.schema.nodes
	const markers = [], notes = new Map(), sections = []
	doc.descendants((node, pos) => {
		if (node.type === footnotes) {
			sections.push({ node, pos })
			node.forEach(note => { if (!notes.has(note.attrs.id)) notes.set(note.attrs.id, note.content) })
			return false
		}
		if (node.type === footnoteRef) markers.push({ node, pos })
	})
	// Each marker in reading order, with its number and note. A marker whose id is already
	// taken was copied and pasted: it becomes a footnote of its own, starting with a copy of the note.
	const wanted = [], seen = new Set()
	markers.forEach(({ node, pos }, index) => {
		let { id } = node.attrs
		const text = notes.get(id) ?? removed.get(id) ?? null
		if (!id || seen.has(id)) id = newFootnoteId()
		seen.add(id)
		const number = index + 1
		if (id !== node.attrs.id || number !== node.attrs.number) tr.setNodeMarkup(pos, null, { ...node.attrs, id, number })
		wanted.push({ id, number, text })
	})
	for (const [id, text] of notes) if (!seen.has(id)) removed.set(id, text)
	const last = sections.length === 1 && sections[0].pos + sections[0].node.nodeSize === doc.content.size && sections[0].node
	const inOrder = last
		? last.childCount === wanted.length
			&& wanted.every(({ id, number }, i) => last.child(i).attrs.id === id && last.child(i).attrs.number === number)
		: !sections.length && !wanted.length
	if (!inOrder) {
		if (!wanted.length && sections.length === doc.childCount) tr.insert(0, paragraph.create()) // never leave the document empty
		for (const { node, pos } of [...sections].reverse()) {
			const from = tr.mapping.map(pos)
			tr.delete(from, from + node.nodeSize)
		}
		if (wanted.length) {
			const notesInOrder = wanted.map(({ id, number, text }) => footnote.create({ id, number }, text ?? paragraph.create()))
			tr.insert(tr.doc.content.size, footnotes.create(null, notesInOrder))
		}
	}
	return tr.docChanged ? tr : null
}

function findFootnote(type, id) {
	let found = null
	editor.state.doc.descendants((node, pos) => {
		if (found) return false
		if (node.type.name === type && node.attrs.id === id) found = { node, pos }
	})
	return found
}

// Go to a note (type 'footnote', cursor at the end of its text) or a marker ('footnoteRef',
// cursor just after it), bringing it to the middle of the window with a brief highlight.
function goToFootnote(type, id) {
	const target = id && findFootnote(type, id)
	if (!target) return false
	// the end of the note's last paragraph, or just after the marker
	const pos = type === 'footnote' ? target.pos + target.node.nodeSize - 2 : target.pos + 1
	editor.chain().focus().setTextSelection(pos).run()
	const dom = editor.view.nodeDOM(target.pos)
	if (dom instanceof HTMLElement) {
		dom.scrollIntoView({ block: 'center' })
		dom.classList.remove('flash')
		void dom.offsetWidth // so the highlight plays again
		dom.classList.add('flash')
	}
	return true
}

// The note a position is in, and its depth, or null.
function noteAround($pos) {
	for (let depth = $pos.depth; depth > 0; depth--) {
		if ($pos.node(depth).type.name === 'footnote') return { node: $pos.node(depth), depth }
	}
	return null
}

const inFootnote = () => !!editor && !!noteAround(editor.state.selection.$from)

// Footnotes go in body text, headers, emails, journals and captions, but not in code or a note.
function canAddFootnote() {
	const { $to } = editor.state.selection
	return !inFootnote() && $to.parent.canReplaceWith($to.index(), $to.index(), editor.schema.nodes.footnoteRef)
}

// A new footnote just after the cursor (or after the selected text), then on to its note to type it.
function addFootnote() {
	if (!editor || !canAddFootnote()) return false
	const id = newFootnoteId()
	editor.chain().focus().insertContentAt(editor.state.selection.to, { type: 'footnoteRef', attrs: { id } }).run()
	return goToFootnote('footnote', id)
}

// ---------------------------------------------------------------- email sender colours
//
// Senders and their colours are a setting of the documents folder (senders.json), not of
// any one document. An email is coloured by looking its From line up in that list, so
// nothing about colour is stored in the document itself.

let senders = [] // [{ name, color }]

const senderKey = name => name.trim().split(/\s+/).join(' ').toLowerCase()

// White or black, whichever reads better on the colour (same rule as bookdoc.text_color_on).
function textColorOn(color) {
	const [r, g, b] = [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16) / 255)
	return 0.299 * r + 0.587 * g + 0.114 * b > 0.6 ? '#000000' : '#ffffff'
}

const SenderColors = Extension.create({
	name: 'senderColors',
	addProseMirrorPlugins() {
		return [new Plugin({
			props: {
				decorations(state) {
					const colors = new Map(senders.map(sender => [senderKey(sender.name), sender.color]))
					const decorations = []
					state.doc.forEach((node, pos) => {
						if (node.type.name !== 'email') return
						const color = colors.get(senderKey(node.firstChild.textContent))
						if (!color) return
						decorations.push(Decoration.node(pos, pos + node.nodeSize, {
							style: `--sender: ${color}; --sender-text: ${textColorOn(color)}`,
						}))
					})
					return DecorationSet.create(state.doc, decorations)
				},
			},
		})]
	},
})

async function loadSenders() {
	try {
		senders = (await (await api('GET', '/api/senders')).json()).senders
	} catch {
		senders = []
	}
}

// The Senders dialog: one row per sender, with a colour and the name as written in From.
function senderRow(sender) {
	const row = document.createElement('div')
	row.className = 'sender-row'
	const color = Object.assign(document.createElement('input'), { type: 'color', value: sender.color, title: 'Colour' })
	const name = Object.assign(document.createElement('input'), {
		type: 'text', value: sender.name, placeholder: 'Name, as written after From:', spellcheck: false,
	})
	const preview = Object.assign(document.createElement('span'), { className: 'sender-preview' })
	const paint = () => {
		preview.textContent = `From: ${name.value || '…'}`
		preview.style.background = color.value
		preview.style.color = textColorOn(color.value)
	}
	color.addEventListener('input', paint)
	name.addEventListener('input', paint)
	paint()
	const remove = Object.assign(document.createElement('button'), { type: 'button', textContent: 'Remove' })
	remove.addEventListener('click', () => row.remove())
	row.append(color, name, preview, remove)
	return row
}

// Names used in From lines of the open document that have no colour yet: offered as rows to fill in.
function unlistedSenders() {
	const known = new Set(senders.map(sender => senderKey(sender.name)))
	const names = []
	editor.state.doc.forEach(node => {
		if (node.type.name !== 'email') return
		const name = node.firstChild.textContent.trim()
		if (name && !known.has(senderKey(name))) {
			known.add(senderKey(name))
			names.push(name)
		}
	})
	return names
}

const NEW_SENDER_COLORS = ['#b3261e', '#1a5fb4', '#26734d', '#8e44ad', '#b25e00', '#0e7c86', '#a3195b', '#5c6b1e']

function openSenders() {
	const rows = $('sender-rows')
	const fresh = unlistedSenders().map((name, i) => ({
		name, color: NEW_SENDER_COLORS[(senders.length + i) % NEW_SENDER_COLORS.length],
	}))
	rows.replaceChildren(...[...senders, ...fresh].map(senderRow))
	$('senders-dialog').returnValue = '' // so Escape after an earlier Save doesn't save again
	$('senders-dialog').showModal()
}

async function saveSenders() {
	const list = [...document.querySelectorAll('#sender-rows .sender-row')]
		.map(row => ({ color: row.children[0].value, name: row.children[1].value.trim() }))
		.filter(sender => sender.name)
	try {
		const response = await fetch('/api/senders', {
			method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(list),
		})
		if (!response.ok) throw new Error(`${response.status} ${response.statusText}`)
		senders = (await response.json()).senders
		editor.view.dispatch(editor.state.tr) // redraw the emails in their new colours
		say('Senders saved')
	} catch (error) {
		say(`Could not save senders: ${error.message}`, true)
	}
}

// A picture with a caption. The caption is the node's text; the picture is an attribute.
const Figure = Node.create({
	name: 'figure',
	group: 'block',
	content: 'inline*',
	defining: true,
	isolating: true,
	addAttributes() {
		// width: inches, as chosen with the resize handle; null for the picture's own size
		return { src: { default: null }, width: { default: null } }
	},
	parseHTML: () => [{
		tag: 'figure',
		contentElement: 'figcaption',
		getAttrs: element => {
			const image = element.querySelector('img')
			const width = /^([\d.]+)in$/.exec(image?.style.width || '')
			return { src: image?.getAttribute('src'), width: width ? Number(width[1]) : null }
		},
	}],
	renderHTML: ({ node }) => ['figure',
		['img', { src: node.attrs.src, style: node.attrs.width ? `width: ${node.attrs.width}in` : null }],
		['figcaption', 0]],
	// The caption is optional. While it is empty and the cursor is elsewhere it takes up no
	// room; clicking the picture puts the cursor in it, which opens it up for typing.
	addNodeView() {
		return ({ node, editor, getPos }) => {
			const dom = document.createElement('figure')
			const frame = document.createElement('div')
			frame.className = 'figure-frame'
			frame.contentEditable = 'false'
			const image = document.createElement('img')
			image.src = node.attrs.src
			image.draggable = false
			image.title = 'Click to add or edit the caption'
			if (node.attrs.width) image.style.width = `${node.attrs.width}in`
			image.addEventListener('load', () => learnRatio(image))
			const remove = Object.assign(document.createElement('button'), {
				type: 'button', className: 'figure-remove', textContent: '✕', title: 'Remove picture',
				ariaLabel: 'Remove picture',
			})
			const resize = Object.assign(document.createElement('span'), {
				className: 'figure-resize', title: 'Drag to resize. Double-click: alone, the picture\u2019s own size; in a row, all one height, filling the column.',
			})
			// the width in inches, to type rather than drag
			const size = Object.assign(document.createElement('label'), { className: 'figure-size' })
			const sizeName = document.createElement('span')
			const sizeField = Object.assign(document.createElement('input'), {
				type: 'text', inputMode: 'decimal', spellcheck: false, autocomplete: 'off',
				title: 'Width in inches, then Enter. Up and Down arrows: to the next 0.1in (with Shift, the next 0.5in).',
			})
			size.append(sizeName, sizeField, document.createTextNode('in'))
			frame.append(image, remove, size, resize)
			const caption = document.createElement('figcaption')
			dom.append(frame, caption)

			const current = () => editor.state.doc.nodeAt(getPos())
			const toCaption = event => {
				event.preventDefault()
				editor.chain().focus().setTextSelection(getPos() + 1 + current().content.size).run()
			}
			image.addEventListener('mousedown', toCaption)
			// A click on an empty caption's prompt would otherwise land beside it, not in it.
			caption.addEventListener('mousedown', event => {
				if (current().content.size === 0) toCaption(event)
			})
			// Resizing: the width follows the pointer (both edges move, the picture being centred) and
			// the height follows the width. The style's max_width_in caps it, as the CSS does here.
			// In a row each picture has its own width: resizing one first fixes the others at the
			// widths they are drawn at, so only the one being resized changes; and the row may be
			// no wider than the column.
			// (null too once this view has been replaced: ProseMirror draws a picture afresh when it changes)
			const gone = () => typeof getPos() !== 'number'
			const row = () => {
				if (gone()) return null
				const $pos = editor.state.doc.resolve(getPos())
				if ($pos.parent.type.name !== 'figureRow') return null
				const dom = editor.view.nodeDOM($pos.before())
				const images = [...dom.querySelectorAll(':scope > figure > .figure-frame > img')]
				const gaps = (images.length - 1) * (parseFloat(getComputedStyle(dom).columnGap) || 0)
				return {
					pos: $pos.before(), dom, index: $pos.index(), gaps,
					widths: images.map(each => each.offsetWidth), // as drawn, in CSS pixels
					heights: images.map(each => each.offsetHeight),
				}
			}
			// the most this picture may be, in CSS pixels: in a row, what the others leave of the column
			const room = within => columnPixels() - (within
				? within.gaps + within.widths.reduce((sum, width, index) => sum + (index === within.index ? 0 : width), 0)
				: 0)
			// width: CSS pixels, or null (alone: the picture's own size; in a row: all one height, filling it)
			const setWidth = width => {
				const within = row()
				if (!within) {
					const inches = width === null ? null : Math.round(width / 96 * 100) / 100
					editor.view.dispatch(editor.state.tr.setNodeMarkup(getPos(), null, { ...current().attrs, width: inches }))
				} else if (width === null) {
					setRowWidths(within.pos, null)
				} else {
					within.widths[within.index] = width
					setRowWidths(within.pos, within.widths.map(each => each / 96))
				}
				setTimeout(() => showSize(true)) // (a picture in a row stays on screen as the row changes)
			}
			// The handle is at the corner that moves as the picture grows, and the drag follows the
			// pointer: the width chosen is the one that puts that corner nearest it. Alone, the picture
			// is centred and its top stays put, so its bottom right corner moves; in a row the bottoms
			// are lined up and the row is centred, so it is the top right corner, which rises as the
			// picture grows (until it is the tallest in the row: then the row grows downwards).
			resize.addEventListener('mousedown', event => {
				event.preventDefault()
				const within = row()
				const scale = image.getBoundingClientRect().width / image.offsetWidth || 1 // the page's zoom
				const startX = event.clientX, startY = event.clientY
				const startWidth = image.offsetWidth, most = room(within)
				const ratio = image.offsetWidth / image.offsetHeight || 1
				// how far the corner has moved (CSS pixels, right and down) with the picture at width w
				const tallest = within ? Math.max(0, ...within.heights.filter((_, index) => index !== within.index)) : 0
				const corner = within
					? w => [(w - startWidth) / 2, Math.max(tallest - w / ratio, 0) - Math.max(tallest - startWidth / ratio, 0)]
					: w => [(w - startWidth) / 2, (w - startWidth) / ratio]
				let width = startWidth
				const follow = move => {
					const x = (move.clientX - startX) / scale, y = (move.clientY - startY) / scale
					let best = Infinity
					for (let w = 48; w <= most; w++) {
						const [cx, cy] = corner(w)
						const off = (cx - x) ** 2 + (cy - y) ** 2
						if (off < best) [best, width] = [off, w]
					}
					if (!within) {
						image.style.width = `${width}px`
						return
					}
					// the row drawn with this picture at its new width, the others as they were
					const widths = within.widths.map((each, index) => index === within.index ? width : each)
					within.dom.style.gridTemplateColumns = widths.map(each => `minmax(0, ${each}fr)`).join(' ')
					within.dom.style.width = `${widths.reduce((sum, each) => sum + each, 0) + within.gaps}px`
				}
				document.addEventListener('mousemove', follow)
				document.addEventListener('mouseup', () => {
					document.removeEventListener('mousemove', follow)
					if (width !== startWidth) setWidth(within ? width : image.offsetWidth) // alone: as drawn, so within the limit
					else if (within) layOutRow(within.dom, editor.state.doc.nodeAt(within.pos)) // as it was
				}, { once: true })
			})
			resize.addEventListener('dblclick', () => setWidth(null))

			// shows the current width; while the box is being typed in, only when asked (force)
			const showSize = (force = false) => {
				if (gone()) return
				// a compact label (↔): on a narrow picture in a row there's little room
				sizeName.textContent = '↔'
				size.title = row()
					? 'Width of this picture, in inches. Empty: the row\u2019s pictures all one height, filling the column.'
					: 'Width of the picture, in inches. Empty: its own size.'
				if ((force || document.activeElement !== sizeField) && image.offsetWidth) {
					sizeField.value = Math.round(image.offsetWidth / 96 * 100) / 100
				}
			}
			image.addEventListener('load', () => showSize())
			image.addEventListener('mousedown', () => setTimeout(showSize)) // selected: the box shows
			sizeField.addEventListener('focus', () => { showSize(true); sizeField.select() })
			const applySize = () => {
				if (gone()) return
				const text = sizeField.value.trim()
				if (!text) return setWidth(null)
				const wanted = parseFloat(text)
				if (!(wanted > 0)) return showSize()
				const width = Math.min(Math.max(wanted * 96, 48), room(row()))
				if (Math.abs(width - image.offsetWidth) >= 0.5) setWidth(width)
				else showSize(true)
			}
			sizeField.addEventListener('keydown', event => {
				if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
					// up or down to the next whole step (0.1in; with Shift, 0.5in), drawn at once: 1.23
					// goes to 1.3 or 1.2. (Worked in hundredths of an inch, which add up exactly.)
					event.preventDefault()
					const step = event.shiftKey ? 50 : 10
					const now = Math.round(image.offsetWidth / 96 * 100)
					const next = event.key === 'ArrowUp'
						? (Math.floor(now / step) + 1) * step
						: (Math.ceil(now / step) - 1) * step
					const width = Math.min(Math.max(next / 100 * 96, 48), room(row()))
					if (Math.abs(width - image.offsetWidth) >= 0.5) setWidth(width)
				} else if (event.key === 'Enter') {
					event.preventDefault()
					applySize()
					editor.view.focus()
				} else if (event.key === 'Escape') {
					event.preventDefault()
					showSize()
					editor.view.focus()
				}
			})
			remove.addEventListener('mousedown', event => event.preventDefault())
			remove.addEventListener('click', () => {
				const pos = getPos()
				editor.chain().focus().deleteRange({ from: pos, to: pos + current().nodeSize }).run()
			})
			return {
				dom,
				contentDOM: caption,
				// a new width is drawn here, rather than the view being made afresh, so that the width
				// box keeps the focus while the arrow keys step through sizes
				update: next => {
					if (next.type.name !== 'figure' || next.attrs.src !== node.attrs.src) return false
					image.style.width = next.attrs.width ? `${next.attrs.width}in` : ''
					return true
				},
				stopEvent: event => frame.contains(event.target), // the picture and its button are ours
				ignoreMutation: mutation => !caption.contains(mutation.target),
			}
		}
	},
	// Marks the picture the cursor is in, so its caption line and Remove button can show.
	addProseMirrorPlugins() {
		return [new Plugin({
			props: {
				decorations(state) {
					const { $from } = state.selection
					if ($from.parent.type.name !== 'figure') return null
					const pos = $from.before()
					return DecorationSet.create(state.doc, [
						Decoration.node(pos, pos + $from.parent.nodeSize, { class: 'active' }),
					])
				},
			},
		})]
	},
	addKeyboardShortcuts() {
		const inCaption = () => this.editor.state.selection.$from.parent.type.name === 'figure'
		// The browser's own up/down can't step into a caption that is taking up no room, nor
		// past the picture above one, so the arrow keys are handled here: moving onto a
		// picture lands in its caption, and moving on from the caption leaves the picture.
		const arrow = direction => () => {
			const { state, view } = this.editor
			const { selection, doc } = state
			const { $from } = selection
			if (!selection.empty || $from.depth === 0) return false
			if (inCaption()) {
				// out past the picture, or past the whole row it sits in (left and right go along the row)
				const edge = doc.resolve(direction < 0 ? $from.before(1) : $from.after(1))
				view.dispatch(state.tr.setSelection(Selection.near(edge, direction)).scrollIntoView())
				return true
			}
			if (!view.endOfTextblock(direction < 0 ? 'up' : 'down')) return false
			const neighbour = doc.maybeChild($from.index(0) + direction)
			if (!neighbour || (neighbour.type.name !== 'figure' && neighbour.type.name !== 'figureRow')) return false
			let start = direction < 0 ? $from.before(1) - neighbour.nodeSize : $from.after(1)
			let figure = neighbour
			if (neighbour.type.name === 'figureRow') {
				// into a row: the first picture's caption going down, the last one's going up
				figure = direction > 0 ? neighbour.firstChild : neighbour.lastChild
				start = direction > 0 ? start + 1 : start + neighbour.nodeSize - 1 - figure.nodeSize
			}
			return this.editor.commands.setTextSelection(start + 1 + figure.content.size)
		}
		return {
			ArrowUp: arrow(-1),
			ArrowDown: arrow(1),
			// Enter leaves the caption for a new paragraph below (rather than splitting the picture in two).
			Enter: () => {
				if (!inCaption()) return false
				const after = this.editor.state.selection.$from.after(1) // after the row, for a picture in one
				return this.editor.chain()
					.insertContentAt(after, { type: 'paragraph' })
					.setTextSelection(after + 1)
					.run()
			},
			// Backspace at the start of the caption removes the picture only once the caption is empty.
			Backspace: () => {
				const { selection } = this.editor.state
				if (!inCaption() || !selection.empty || selection.$from.parentOffset > 0) return false
				if (selection.$from.parent.content.size > 0) return true
				const pos = selection.$from.before()
				const size = selection.$from.parent.nodeSize
				// in a row, the picture just leaves it (FigureRow tidies a row left with one)
				if (selection.$from.node(-1).type.name === 'figureRow') return this.editor.commands.command(({ tr }) => {
					tr.delete(pos, pos + size)
					tr.setSelection(Selection.near(tr.doc.resolve(Math.min(pos, tr.doc.content.size)), -1))
					return true
				})
				return this.editor.commands.command(({ tr }) => {
					tr.replaceWith(pos, pos + size, this.editor.schema.nodes.paragraph.create())
					tr.setSelection(TextSelection.create(tr.doc, pos + 1))
					return true
				})
			},
		}
	},
})

// A picture file stored in the documents folder; its src, or null (and a message) if it can't be.
async function uploadPicture(file) {
	try {
		const response = await api('POST', `/api/image?name=${encodeURIComponent(file.name || 'picture')}`, file)
		return (await response.json()).src
	} catch (error) {
		say(error.message.startsWith('415') ? 'Only PNG and JPEG pictures can be used' : `Could not add picture: ${error.message}`, true)
		return null
	}
}

// Pictures side by side: beside the picture the cursor is in (alone, it becomes a row with
// them; in a row, they join it after it), or else a new row of their own below the block the
// cursor is in. The cursor goes to the first new picture's caption.
async function addPicturesSideBySide(files) {
	const srcs = (await Promise.all(files.map(uploadPicture))).filter(Boolean)
	if (!srcs.length) return false
	const { state } = editor
	const { $from } = state.selection
	const { figure, figureRow, paragraph } = state.schema.nodes
	const pictures = srcs.map(src => figure.create({ src }))
	return editor.chain().focus().command(({ tr }) => {
		let first // where the first new picture goes
		// (a row the pictures join starts again with all its pictures one height, filling the column)
		if ($from.parent.type === figure && $from.node(-1).type === figureRow) {
			const start = $from.before(-1)
			$from.node(-1).forEach((each, offset) => tr.setNodeMarkup(start + 1 + offset, null, { ...each.attrs, width: null }))
			tr.setNodeMarkup(start, null, { ...$from.node(-1).attrs, width: null })
			first = $from.after()
			tr.insert(first, pictures)
		} else if ($from.parent.type === figure) {
			const pos = $from.before()
			const alone = figure.create({ ...$from.parent.attrs, width: null }, $from.parent.content)
			tr.replaceWith(pos, pos + $from.parent.nodeSize, figureRow.create(null, [alone, ...pictures]))
			first = pos + 1 + $from.parent.nodeSize
		} else {
			const block = pictures.length > 1 ? figureRow.create(null, pictures) : pictures[0]
			const top = $from.depth > 0 ? $from.node(1) : null
			let pos
			if ($from.depth === 1 && top.type === paragraph && top.content.size === 0) {
				pos = $from.before(1)
				tr.replaceWith(pos, pos + top.nodeSize, block)
			} else {
				pos = top ? $from.after(1) : state.selection.to
				tr.insert(pos, block)
			}
			first = pictures.length > 1 ? pos + 1 : pos
		}
		tr.setSelection(TextSelection.create(tr.doc, first + 1))
		return true
	}).run()
}

// Upload a picture file to the documents folder, then put it in the document below the
// block the cursor is in (or in place of that block, if it is an empty paragraph).
async function addPicture(file) {
	const src = await uploadPicture(file)
	if (!src) return false
	const { state } = editor
	const { $from } = state.selection
	const figure = state.schema.nodes.figure.create({ src })
	return editor.chain().focus().command(({ tr }) => {
		const top = $from.depth > 0 ? $from.node(1) : null
		let pos
		if ($from.depth === 1 && top.type.name === 'paragraph' && top.content.size === 0) {
			pos = $from.before(1)
			tr.replaceWith(pos, pos + top.nodeSize, figure)
		} else {
			pos = top ? $from.after(1) : state.selection.to
			tr.insert(pos, figure)
		}
		tr.setSelection(TextSelection.create(tr.doc, pos + 1)) // cursor in the caption
		return true
	}).run()
}

function pictureFiles(dataTransfer) {
	return [...(dataTransfer?.files || [])].filter(file => file.type.startsWith('image/'))
}

// ---------------------------------------------------------------- block commands

// ---------------------------------------------------------------- boxes
//
// Emails, journal entries and code blocks are boxes: inserted, filled and deleted, but never
// turned into one another or into paragraphs (cut and paste moves text between them). Body,
// chapter and section are the only styles, and only top-level paragraphs and headers take them.
//
// Inserting a box with body paragraphs selected puts them inside it, which is how paragraphs
// the RTF importer couldn't place get fixed. Otherwise a new, empty box goes below the block
// the cursor is in, or in place of an empty paragraph.

const BOX_NAMES = { email: 'an email', journal: 'a journal entry', code: 'a code block' }
// what text can't run into or out of: the boxes, and pictures and the footnotes too
const BOXES = new Set(['email', 'journal', 'codeBlock', 'figure', 'figureRow', 'footnotes'])

function insertBox(kind) {
	if (!editor) return false
	if (inFootnote()) return say('A footnote holds only text.'), false
	const { state } = editor
	const { $from, $to, empty } = state.selection
	const { email, emailFrom, emailTo, journal, codeBlock, paragraph } = state.schema.nodes
	let paras, from, to
	if (!empty) {
		const range = $from.blockRange($to)
		const picked = []
		if (range && range.depth === 0) for (let i = range.startIndex; i < range.endIndex; i++) picked.push(range.parent.child(i))
		if (!picked.length || picked.some(node => node.type !== paragraph))
			return say(`To put text in ${BOX_NAMES[kind]}, select body paragraphs only. For a new one, click where it should go.`), false
		if (kind === 'code' && picked.some(hasFootnote)) return say('A code block can\u2019t hold footnotes.'), false
		paras = picked.map(p => paragraph.create({ ...p.attrs, note: null }, p.content)) // which answers any import note
		;({ start: from, end: to } = range)
	} else {
		const top = $from.depth > 0 ? $from.node(1) : null
		if (top?.type === paragraph && !top.content.size) {
			from = $from.before(1)
			to = from + top.nodeSize
		} else {
			from = to = top ? $from.after(1) : $from.pos
		}
		paras = [paragraph.create()]
	}
	const text = paras.map(p => p.textContent).join('\n')
	const box = kind === 'email' ? email.create(null, [emailFrom.create(), emailTo.create(), ...paras])
		: kind === 'journal' ? journal.create(null, paras)
		: codeBlock.create(null, text ? state.schema.text(text) : null)
	return editor.chain().focus().command(({ tr }) => {
		tr.replaceWith(from, to, box)
		tr.setSelection(TextSelection.create(tr.doc, from + (kind === 'code' ? 1 : 2))) // in From, the first line, or the code
		tr.scrollIntoView()
		return true
	}).run()
}

function hasFootnote(node) {
	let found = false
	node.descendants(child => { found ||= child.type.name === 'footnoteRef' })
	return found
}

function canStyle() {
	const { from, to } = editor.state.selection
	let ok = true
	editor.state.doc.nodesBetween(from, to, (node, pos, parent) => {
		if (parent.type.name === 'doc' && node.type.name !== 'paragraph' && node.type.name !== 'heading') ok = false
		return false // the top-level blocks are all that matter
	})
	return ok
}

// The edges of a box are firm: Backspace and Delete never merge its text with the text
// outside, nor pull a paragraph out of it. Next to a box, an empty paragraph goes, and any
// other Backspace steps into the box. A box itself goes once it is empty.
const BoxEdges = Extension.create({
	name: 'boxEdges',
	priority: 1000,
	addKeyboardShortcuts() {
		const editor = this.editor
		const isText = node => node.type.name === 'paragraph' || node.type.name === 'heading'
		return {
			Backspace: () => {
				const { selection, doc, schema } = editor.state
				const { $from } = selection
				if (!selection.empty || $from.depth === 0 || $from.parentOffset > 0) return false
				const top = $from.node(1), start = $from.before(1)
				if ($from.depth === 1 && isText(top)) {
					const index = $from.index(0)
					const before = index > 0 ? doc.child(index - 1) : null
					if (!before || !BOXES.has(before.type.name)) return false
					return editor.commands.command(({ tr }) => {
						if (top.type.name === 'paragraph' && !top.content.size) tr.delete(start, start + top.nodeSize)
						tr.setSelection(Selection.near(tr.doc.resolve(start), -1))
						return true
					})
				}
				if (top.type.name === 'journal' && $from.index(1) === 0) {
					const line = $from.before(2)
					if (!top.textContent) return editor.commands.command(({ tr }) => {
						tr.replaceWith(start, start + top.nodeSize, schema.nodes.paragraph.create())
						tr.setSelection(TextSelection.create(tr.doc, start + 1))
						return true
					})
					if (!$from.parent.content.size && top.childCount > 1) return editor.commands.command(({ tr }) => {
						tr.delete(line, line + $from.parent.nodeSize)
						tr.setSelection(TextSelection.create(tr.doc, line + 1))
						return true
					})
					return true
				}
				// an empty code block TipTap turns back into an empty paragraph; a full one stays
				if (top.type.name === 'codeBlock') return top.content.size > 0
				return false
			},
			Delete: () => {
				const { selection, doc } = editor.state
				const { $from } = selection
				if (!selection.empty || $from.depth === 0 || $from.parentOffset < $from.parent.content.size) return false
				const top = $from.node(1), start = $from.before(1)
				if ($from.depth === 1 && isText(top)) {
					const after = doc.maybeChild($from.index(0) + 1)
					if (!after || !BOXES.has(after.type.name)) return false
					if (top.type.name !== 'paragraph' || top.content.size) return true
					return editor.commands.command(({ tr }) => {
						tr.delete(start, start + top.nodeSize)
						tr.setSelection(Selection.near(tr.doc.resolve(start), 1))
						return true
					})
				}
				// the end of a box's last line: nothing to pull in from below
				if (!BOXES.has(top.type.name)) return false
				for (let depth = $from.depth - 1; depth >= 1; depth--) {
					if ($from.index(depth) < $from.node(depth).childCount - 1) return false
				}
				return true
			},
		}
	},
})

const BLOCKS = {
	body: {
		label: 'Body',
		active: e => e.isActive('paragraph') && !e.isActive('journal') && !e.isActive('email'),
		run: e => e.chain().focus().setParagraph().run(),
	},
	chapter: {
		label: 'Chapter header',
		active: e => e.isActive('heading', { level: 1 }),
		run: e => e.chain().focus().toggleHeading({ level: 1 }).run(),
	},
	section: {
		label: 'Section header',
		active: e => e.isActive('heading', { level: 2 }),
		run: e => e.chain().focus().toggleHeading({ level: 2 }).run(),
	},
	email: {
		label: 'Email',
		active: e => e.isActive('email'),
		run: () => insertBox('email'),
	},
	journal: {
		label: 'Journal entry',
		active: e => e.isActive('journal'),
		run: () => insertBox('journal'),
	},
	code: {
		label: 'Code block',
		active: e => e.isActive('codeBlock'),
		run: () => insertBox('code'),
	},
	figure: {
		label: 'Picture',
		active: e => e.isActive('figure'),
		run: () => $('picture-file').click(),
	},
	figures: {
		label: 'Pictures side by side',
		active: e => e.isActive('figureRow'),
		run: () => $('pictures-file').click(),
	},
	dinkus: {
		label: 'Dinkus',
		active: e => e.isActive('horizontalRule'),
		run: e => {
			const { $from } = e.state.selection
			// in body text or a header it goes at the cursor; in a box or caption, below it
			if ($from.depth <= 1 && ($from.depth === 0 || $from.parent.type.name === 'paragraph' || $from.parent.type.name === 'heading'))
				return e.chain().focus().setHorizontalRule().run()
			return e.chain().focus().insertContentAt($from.after(1), { type: 'horizontalRule' }).run()
		},
	},
}

// ---------------------------------------------------------------- import notes
//
// The RTF importer leaves a note on any paragraph it could not match to a style
// (<p data-note="…">). The notes are listed beside the page until each paragraph is given
// a style or its note is dismissed. They are saved with the document, never exported.

const Notes = Extension.create({
	name: 'notes',
	addGlobalAttributes() {
		return [{
			types: ['paragraph'],
			attributes: {
				note: {
					default: null,
					keepOnSplit: false,
					parseHTML: element => element.getAttribute('data-note'),
					renderHTML: attributes => (attributes.note ? { 'data-note': attributes.note } : {}),
				},
			},
		}]
	},
})

function notedParagraphs() {
	const found = []
	editor.state.doc.descendants((node, pos) => {
		if (node.type.name === 'paragraph' && node.attrs.note) found.push({ pos, note: node.attrs.note, text: node.textContent })
	})
	return found
}

function clearNotes(from, to) {
	const { state } = editor
	const tr = state.tr
	state.doc.nodesBetween(from, to, (node, pos) => {
		if (node.type.name === 'paragraph' && node.attrs.note) tr.setNodeAttribute(pos, 'note', null)
	})
	if (tr.docChanged) editor.view.dispatch(tr)
}

// Choosing a style for a paragraph (Body included) answers its note.
function applyStyle(key) {
	// Text in a box stays in it (see "boxes").
	if (!canStyle()) return say(inFootnote()
		? 'A footnote has no other styles. To remove it, delete its number in the text.'
		: 'Styles are for body text and headers. Text in a box stays there: cut and paste to move it out.'), false
	const { from, to } = editor.state.selection
	clearNotes(from, to)
	return BLOCKS[key].run(editor)
}

let problemsShown = ''
let importReport = null

function refreshProblems() {
	const noted = notedParagraphs()
	const key = JSON.stringify(noted) + (importReport ? 'r' : '')
	if (key === problemsShown) return
	problemsShown = key
	$('problems-unknown').hidden = !noted.length
	$('problems-count').textContent = noted.length ? `(${noted.length})` : ''
	$('problem-list').replaceChildren(...noted.map((item, index) => {
		const row = document.createElement('li')
		const go = Object.assign(document.createElement('button'), { type: 'button', className: 'problem-go' })
		const excerpt = Object.assign(document.createElement('strong'), { textContent: item.text.slice(0, 80) || '(empty paragraph)' })
		const note = Object.assign(document.createElement('span'), { textContent: item.note })
		go.append(excerpt, note)
		// positions are looked up afresh on click: the list can be older than the last keystroke
		go.addEventListener('click', () => {
			const target = notedParagraphs()[index]
			if (target) editor.chain().focus().setTextSelection(target.pos + 1).scrollIntoView().run()
		})
		const dismiss = Object.assign(document.createElement('button'), { type: 'button', textContent: 'Dismiss', title: 'Keep it as body text' })
		dismiss.addEventListener('click', () => {
			const target = notedParagraphs()[index]
			if (target) clearNotes(target.pos, target.pos + 1)
		})
		row.append(go, dismiss)
		return row
	}))
	$('import-report').hidden = !importReport
	$('problems').hidden = !noted.length && !importReport
}

function showImportReport(report) {
	importReport = report
	if (report) {
		const blanks = report.blank_lines ? ` Blank lines dropped: ${report.blank_lines} (spacing is automatic).` : ''
		$('import-summary').textContent = `${report.summary}.${blanks}`
		$('import-fixed').replaceChildren(...report.fixed.map(issue => {
			const row = document.createElement('li')
			const excerpt = Object.assign(document.createElement('strong'), { textContent: issue.text })
			const message = Object.assign(document.createElement('span'), { textContent: issue.message })
			row.append(excerpt, message)
			return row
		}))
	}
	problemsShown = ''
	if (editor) refreshProblems()
}

async function importRtf(file) {
	if (dirty && !confirm('Discard unsaved changes?')) return
	const name = file.name.replace(/\.rtf$/i, '')
	let result
	try {
		const response = await fetch(`/api/import?name=${encodeURIComponent(name)}`, { method: 'POST', body: file })
		result = await response.json()
		if (!response.ok) throw new Error(result.error || response.statusText)
	} catch (error) {
		return say(`Could not import ${file.name}: ${error.message}`, true)
	}
	// not on disk until saved, under the RTF's name unless it is changed first
	currentFile = null
	$('doc-name').value = name
	createEditor(result.html)
	setDirty(true)
	showImportReport(result.report)
	say(`Imported ${file.name}. Not saved yet: check its name, top left, then save.`)
}

// Shortcuts for the styles that TipTap doesn't already give one (it has Ctrl+Alt+1, 2 and C).
// Ctrl+Alt+0 is TipTap's too, but only for plain paragraphs: ours also unwraps emails and journals.
const StyleShortcuts = Extension.create({
	name: 'styleShortcuts',
	priority: 1000,
	addKeyboardShortcuts() {
		return {
			'Mod-Alt-0': () => (applyStyle('body'), true),
			// TipTap has its own for these three; ours keep styles out of boxes, and make C insert one
			'Mod-Alt-1': () => (applyStyle('chapter'), true),
			'Mod-Alt-2': () => (applyStyle('section'), true),
			'Mod-Alt-c': () => (insertBox('code'), true),
			'Mod-Alt-e': () => (insertBox('email'), true),
			'Mod-Alt-j': () => (insertBox('journal'), true),
			'Mod-Alt-f': () => (addFootnote(), true),
			// in a note, Ctrl+Enter goes back to its marker in the text (elsewhere it is TipTap's line break)
			'Mod-Enter': () => {
				const at = noteAround(editor.state.selection.$from)
				return !!at && goToFootnote('footnoteRef', at.node.attrs.id)
			},
			// the same as the buttons (see applyMark), rather than TipTap's own
			'Mod-b': () => applyMark('bold'),
			'Mod-i': () => applyMark('italic'),
			'Mod-e': () => applyMark('code'),
		}
	},
})

// ---------------------------------------------------------------- the editor

const $ = id => document.getElementById(id)
let editor = null
let currentFile = null // the document's file in the folder, or null for a new one not yet named and saved
let dirty = false

function createEditor(html) {
	if (editor) editor.destroy()
	// A fresh editor per document, so Undo can never reach back into the previous one.
	editor = new Editor({
		element: $('editor'),
		extensions: [
			StarterKit.configure({
				heading: { levels: [1, 2] },
				blockquote: false,
				bulletList: false,
				orderedList: false,
				listItem: false,
				strike: false,
				horizontalRule: false, // replaced by Dinkus
				// No "gap cursor" (the horizontal one ProseMirror shows between two boxes): every box
				// can be entered and left as text, and Enter on an empty last line leaves one.
				gapcursor: false,
			}),
			BoxEdges,
			Dinkus,
			Typing,
			KeepTogether,
			Journal,
			emailField('emailFrom', 'email-from'),
			emailField('emailTo', 'email-to'),
			Email,
			StyleShortcuts,
			Notes,
			SenderColors,
			Figure,
			FigureRow,
			FootnoteRef,
			Footnote,
			Footnotes,
			FootnoteKeeper,
		],
		editorProps: {
			handleTextInput: typeQuote,
			handleDOMEvents: {
				// a footnote's number in the text goes to its note, and the note's number comes back
				click: (view, event) => {
					const marker = event.target.closest?.('sup.fnref')
					const back = event.target.closest?.('a.fnback')
					if (!marker && !back) return false
					event.preventDefault()
					if (marker) goToFootnote('footnote', idAfter('fnref-', marker.querySelector('a')?.id))
					else goToFootnote('footnoteRef', back.closest('div.footnote')?.dataset.id)
					return true
				},
			},
			// pictures pasted from the clipboard (a screenshot, say) or dropped from a folder
			handlePaste: (view, event) => {
				if (!event.clipboardData) return false // the plain-text paste just below, coming round again
				// a note holds only paragraphs, so what is pasted into one arrives as plain text, a paragraph a line
				if (inFootnote()) {
					view.pasteText(event.clipboardData.getData('text/plain'))
					return true
				}
				const files = pictureFiles(event.clipboardData)
				if (!files.length) return false
				files.forEach(addPicture)
				return true
			},
			handleDrop: (view, event) => {
				const files = pictureFiles(event.dataTransfer)
				if (!files.length) return false
				event.preventDefault()
				files.forEach(addPicture)
				return true
			},
		},
		content: html,
		autofocus: 'start',
		onUpdate: () => setDirty(true),
		onTransaction: () => {
			refreshToolbar()
			refreshProblems()
		},
	})
	// number the footnotes of the document as loaded (not an edit: it can't be undone, and isn't unsaved)
	editor.view.dispatch(editor.state.tr.setMeta(footnotesKey, true).setMeta('addToHistory', false))
	applySpellcheck()
	setDirty(false)
	refreshToolbar()
	refreshProblems()
}

function refreshToolbar() {
	if (!editor) return
	let current = ''
	let currentItem = null
	for (const button of document.querySelectorAll('[data-block]')) {
		const block = BLOCKS[button.dataset.block]
		const active = block.active(editor)
		button.classList.toggle('active', active)
		if (active) {
			current = block.label
			currentItem = button.closest('#style-menu') ? button : null
		}
	}
	// The style button names the style the cursor is in, drawn in that style's own font.
	const look = currentItem ? getComputedStyle(currentItem) : null
	if (inFootnote()) current = 'Footnote'
	$('style-current').textContent = currentItem?.firstChild.textContent || current || 'No style'
	Object.assign($('style-current').style, {
		fontFamily: look?.fontFamily ?? '', fontWeight: look?.fontWeight ?? '', fontStyle: look?.fontStyle ?? '',
	})
	for (const button of document.querySelectorAll('[data-mark]')) {
		const mark = button.dataset.mark
		button.classList.toggle('active', editor.isActive(mark))
		// bold and italic can be applied inside inline code, where they take the code off first
		button.disabled = !(mark !== 'code' && editor.isActive('code')) && !editor.can().toggleMark(mark)
	}
	refreshPictureTools()
	$('footnote').disabled = !canAddFootnote()
	$('style-button').disabled = !canStyle()
	$('status-block').textContent = current
	// the whole document's words, and the selection's too while there is one
	const { from, to, empty } = editor.state.selection
	const all = `${countWords(editor.getText()).toLocaleString()} words`
	const picked = empty ? 0 : countWords(editor.state.doc.textBetween(from, to, ' ', ''))
	$('status-words').textContent = picked ? `${all} · ${picked.toLocaleString()} selected` : all
}

// ---------------------------------------------------------------- the Picture group
//
// Shown while the cursor is in a picture's caption. For a picture in a row: Same height (the
// row's other pictures made the height of this one) and Full width (all one height, filling
// the column). For a picture alone: Full width (as wide as the column) and Own size.

// The picture the cursor is in, and its row if it is in one:
// { pos, node, row: { pos, node, index (of the picture in the row) } }.
function pictureHere() {
	const { $from } = editor.state.selection
	if ($from.parent.type.name !== 'figure') return null
	const row = $from.node(-1).type.name === 'figureRow'
		? { pos: $from.before(-1), node: $from.node(-1), index: $from.index(-1) }
		: null
	return { pos: $from.before(), node: $from.parent, row }
}

// The widths (inches) that make a row's pictures all the height of the one at row.index, as it
// is drawn now; or, if together they would be wider than the column, all one height filling it.
function sameHeightWidths(row) {
	const dom = editor.view.nodeDOM(row.pos)
	const images = [...dom.querySelectorAll(':scope > figure > .figure-frame > img')]
	const height = images[row.index].offsetHeight / 96
	const ratios = []
	row.node.forEach(figure => ratios.push(pictureRatios.get(figure.attrs.src) || 1))
	const widths = ratios.map(ratio => height * ratio)
	const room = (columnPixels() - (images.length - 1) * (parseFloat(getComputedStyle(dom).columnGap) || 0)) / 96
	const total = widths.reduce((a, b) => a + b, 0)
	return total > room ? widths.map(width => width * room / total) : widths
}

const columnInches = () => Math.floor(columnPixels() / 96 * 100) / 100

function refreshPictureTools() {
	const here = pictureHere()
	$('picture-tools').hidden = !here
	if (!here) return
	const { row } = here
	$('picture-same-height').hidden = !row
	$('picture-own-size').hidden = !!row
	$('picture-full-width').title = row
		? 'The pictures in this row all one height, filling the column'
		: 'The picture as wide as the column'
	if (row) {
		const widths = [], ratios = []
		row.node.forEach(figure => {
			widths.push(figure.attrs.width)
			ratios.push(pictureRatios.get(figure.attrs.src) || 1)
		})
		const automatic = !widths.every(Boolean) // all one height already (see layOutRow)
		const heights = widths.map((width, index) => width / ratios[index])
		const even = automatic || Math.max(...heights) - Math.min(...heights) < 0.03
		$('picture-same-height').classList.toggle('active', even)
		$('picture-full-width').classList.toggle('active', automatic && !row.node.attrs.width)
	} else {
		const { width } = here.node.attrs
		$('picture-own-size').classList.toggle('active', !width)
		$('picture-full-width').classList.toggle('active', !!width && width >= columnInches())
	}
}

function pictureSameHeight() {
	const here = pictureHere()
	if (here?.row) setRowWidths(here.row.pos, sameHeightWidths(here.row))
}

function pictureFullWidth() {
	const here = pictureHere()
	if (!here) return
	if (here.row) return setRowWidths(here.row.pos, null)
	editor.view.dispatch(editor.state.tr.setNodeMarkup(here.pos, null, { ...here.node.attrs, width: columnInches() }))
}

function pictureOwnSize() {
	const here = pictureHere()
	if (here && !here.row) editor.view.dispatch(editor.state.tr.setNodeMarkup(here.pos, null, { ...here.node.attrs, width: null }))
}

// words are what lies between spaces (footnote numbers count as nothing)
const countWords = text => text.split(/\s+/).filter(Boolean).length

function setDirty(value) {
	dirty = value
	$('status-file').textContent = currentFile
		? currentFile + (dirty ? ' (unsaved changes)' : '')
		: 'Not saved yet: give it a name'
	document.title = (dirty ? '• ' : '') + (displayName() || 'Untitled')
}

function say(message, isError = false) {
	$('status-message').textContent = message
	$('status-message').classList.toggle('error', isError)
}

// ---------------------------------------------------------------- files

async function api(method, url, body) {
	const response = await fetch(url, { method, body })
	if (!response.ok) throw new Error(`${response.status} ${response.statusText}`)
	return response
}

async function listFiles() {
	return (await api('GET', '/api/files')).json() // { files, folder }
}

async function openFile(name) {
	const html = await (await api('GET', `/api/doc/${encodeURIComponent(name)}`)).text()
	showImportReport(null)
	currentFile = name
	$('doc-name').value = displayName()
	createEditor(html)
	remember('lastFile', name)
	say(`Opened ${displayName()}`)
}

// ---- the name field (top left): the document's name, edited in place
//
// Renaming a saved document renames its file. A new document has no file until it has a
// name: giving it one saves it, and so does Save once it has one.

const NAME_OK = /^[\w\- .()]+$/
const asName = text => text.trim().replace(/\.html$/i, '')

function displayName() {
	return currentFile ? currentFile.replace(/\.html$/i, '') : asName($('doc-name').value)
}

function nameIsUsable(name) {
	if (!name) return say('A document needs a name.', true), false
	if (!NAME_OK.test(name)) return say('Use only letters, numbers, spaces, and - _ . ( ) in a name.', true), false
	return true
}

async function commitName() {
	const field = $('doc-name')
	const name = asName(field.value)
	if (!currentFile) {
		if (name) await save()
		return setDirty(dirty)
	}
	const old = displayName()
	if (name === old || !nameIsUsable(name)) return (field.value = old)
	try {
		await api('POST', `/api/rename/${encodeURIComponent(currentFile)}?to=${encodeURIComponent(name + '.html')}`)
	} catch (error) {
		say(error.message.startsWith('409') ? `There is already a document called \u201c${name}\u201d.` : `Could not rename: ${error.message}`, true)
		field.value = old
		return
	}
	currentFile = name + '.html'
	field.value = name
	remember('lastFile', currentFile)
	setDirty(dirty)
	say(`Renamed to ${name}`)
}

async function save() {
	if (!editor) return false
	if (!currentFile) return saveNew()
	try {
		await api('PUT', `/api/doc/${encodeURIComponent(currentFile)}`, editor.getHTML())
		setDirty(false)
		say(`Saved ${new Date().toLocaleTimeString()}`)
		return true
	} catch (error) {
		say(`Save failed: ${error.message}`, true)
		return false
	}
}

// ---- printing and exporting
//
// The master copy is the document's own HTML in the folder. From it come: a printout or PDF
// (the print view: US Letter pages, looking as the document does here); the same page as a
// file that stands alone; a .docx, the format Google Docs converts most faithfully; and RTF.

// Print / Save as PDF: the print view in a new tab, which opens the print dialog itself.
async function printDocument() {
	// the tab is opened now, while this still counts as the user's click: later, it would be a pop-up
	const view = window.open('about:blank', '_blank')
	if (!(await save())) return view?.close()
	if (!view) return say('The print view was blocked. Allow pop-ups for this page, then try again.', true)
	view.location = `/print/${encodeURIComponent(currentFile)}`
	say('Print view opened. To make a PDF, choose Save as PDF in the print dialog.')
}

const EXPORTS = {
	html: { ext: '.html', type: 'text/html', description: 'Web page' },
	docx: { ext: '.docx', type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', description: 'Word document' },
	rtf: { ext: '.rtf', type: 'application/rtf', description: 'Rich Text Format' },
}

// Export: ask where to put the file (the browser's Save dialog, which remembers the folder
// used last time), save the document, have the server make the file, and write it there.
// A browser without the dialog (Firefox) downloads the file instead.
async function exportAs(format) {
	const { ext, type, description } = EXPORTS[format]
	if (!currentFile) return save() // which asks for a name first
	const suggestedName = currentFile.replace(/\.html$/i, ext)
	let target = null
	if (window.showSaveFilePicker) {
		try {
			// asked first, while this still counts as the user's click: only then may the dialog open
			target = await window.showSaveFilePicker({
				id: `export-${format}`, suggestedName, types: [{ description, accept: { [type]: [ext] } }],
			})
		} catch (error) {
			if (error.name === 'AbortError') return say('Export cancelled')
			target = null // the dialog isn't allowed here after all: download instead
		}
	}
	if (!(await save())) return
	try {
		const file = await (await api('POST', `/api/export/${encodeURIComponent(currentFile)}?format=${format}`)).blob()
		if (target) {
			const writer = await target.createWritable()
			await writer.write(file)
			await writer.close()
			say(`Exported ${target.name}` + (format === 'docx' ? '. In Google Drive, upload it and choose Open with Google Docs.' : ''))
		} else {
			const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(file), download: suggestedName })
			link.click()
			setTimeout(() => URL.revokeObjectURL(link.href), 10000)
			say(`Exported ${suggestedName} to your downloads`)
		}
	} catch (error) {
		say(`Export failed: ${error.message}`, true)
	}
}

// A document's first save: under the name in the name field, which must be a new one.
async function saveNew() {
	const field = $('doc-name')
	const name = asName(field.value)
	if (!name) {
		say('Give the document a name (top left) to save it.')
		field.focus()
		return false
	}
	if (!nameIsUsable(name)) return field.focus(), false
	try {
		await api('PUT', `/api/doc/${encodeURIComponent(name + '.html')}?new=1`, editor.getHTML())
	} catch (error) {
		say(error.message.startsWith('409')
			? `There is already a document called \u201c${name}\u201d. Choose another name.`
			: `Save failed: ${error.message}`, true)
		field.focus()
		field.select()
		return false
	}
	currentFile = name + '.html'
	field.value = name
	remember('lastFile', currentFile)
	setDirty(false)
	say(`Saved as ${name}`)
	return true
}

// New: an empty document straight away, "Untitled" until it is given a name (which saves it).
function newFile() {
	if (dirty && !confirm('Discard unsaved changes?')) return
	currentFile = null
	showImportReport(null)
	$('doc-name').value = ''
	createEditor('<p></p>')
	editor.view.focus() // straight into the text (TipTap's own focus waits for the next frame)
	say('New document. Give it a name, top left, to save it.')
}

// Open: the documents in the folder, with a box to narrow them down by name.
async function showOpenDialog() {
	const { files, folder } = await listFiles()
	const fill = () => {
		const wanted = $('open-filter').value.trim().toLowerCase()
		const shown = files.filter(file => file.toLowerCase().includes(wanted))
		$('open-list').replaceChildren(...shown.map((file, index) => {
			const button = Object.assign(document.createElement('button'), {
				type: 'button', textContent: file.replace(/\.html$/i, ''),
				className: (file === currentFile ? 'current ' : '') + (index === 0 && wanted ? 'first' : ''),
			})
			button.addEventListener('click', () => chooseFile(file))
			const item = document.createElement('li')
			item.append(button)
			return item
		}))
		if (!shown.length) {
			const item = Object.assign(document.createElement('li'), { className: 'empty', textContent: files.length ? 'No document has that in its name.' : 'No documents yet.' })
			$('open-list').append(item)
		}
		return shown
	}
	$('open-folder').textContent = `In ${folder}`
	$('open-filter').value = ''
	$('open-filter').oninput = fill
	$('open-filter').onkeydown = event => {
		if (event.key !== 'Enter') return
		event.preventDefault() // rather than close the dialog
		const [first] = fill()
		if (first) chooseFile(first)
	}
	fill()
	$('open-dialog').showModal()
	$('open-filter').focus()
}

async function chooseFile(file) {
	$('open-dialog').close()
	if (file === currentFile) return editor?.view.focus()
	if (dirty && !confirm('Discard unsaved changes?')) return
	await openFile(file)
}

// localStorage is only a convenience; the app works without it
function remember(key, value) {
	try { localStorage.setItem(key, value) } catch {}
}
function recall(key) {
	try { return localStorage.getItem(key) } catch { return null }
}

// ---------------------------------------------------------------- wiring

for (const button of document.querySelectorAll('[data-block]')) {
	button.addEventListener('click', () => {
		if (button.closest('#style-menu')) applyStyle(button.dataset.block)
		else if (inFootnote()) say('Pictures and dinkuses go in the text, not in a footnote.')
		else BLOCKS[button.dataset.block].run(editor)
	})
}

// Menus (File, Insert, Style): a button that opens a list. Choosing an item, clicking
// elsewhere or Escape closes it; while one is open, pointing at another menu opens that
// one instead, as in a menu bar. Mouse presses in menus don't take the focus, so the
// text selection stays put for the item to act on.
const menus = [...document.querySelectorAll('.menu')]

function openMenu(menu, open) {
	for (const other of menus) {
		const show = other === menu && open
		other.querySelector('[role=menu]').hidden = !show
		other.querySelector('.menu-button').setAttribute('aria-expanded', String(show))
	}
}
const closeMenus = () => openMenu(null, false)

for (const menu of menus) {
	const button = menu.querySelector('.menu-button')
	const list = menu.querySelector('[role=menu]')
	menu.addEventListener('mousedown', event => event.preventDefault())
	button.addEventListener('click', () => openMenu(menu, list.hidden))
	button.addEventListener('mouseenter', () => {
		if (menus.some(other => other !== menu && !other.querySelector('[role=menu]').hidden)) openMenu(menu, true)
	})
	list.addEventListener('click', event => { if (event.target.closest('[role^=menuitem]')) closeMenus() })
}
document.addEventListener('mousedown', event => {
	if (!event.target.closest('.menu')) closeMenus()
})
document.addEventListener('keydown', event => {
	if (event.key === 'Escape') closeMenus()
})
// Bold, italic and inline code, from the buttons and Ctrl+B, Ctrl+I and Ctrl+E.
// - Spaces at either end of the selection are left out, so a double-clicked word (which on
//   Windows takes the space after it too) is formatted without its space.
// - Bold and italic can't sit inside inline code, so applying one there takes the code off first.
function applyMark(mark) {
	const chain = editor.chain().focus()
	const { from, to, empty } = editor.state.selection
	if (!empty) {
		const trimmed = withoutEdgeSpaces(from, to)
		if (trimmed) chain.setTextSelection(trimmed)
	}
	if (mark !== 'code' && editor.isActive('code')) chain.unsetMark('code')
	return chain.toggleMark(mark).run()
}

// The range from..to without the spaces (and paragraph ends) at either end, or null if
// that leaves nothing.
function withoutEdgeSpaces(from, to) {
	const { doc } = editor.state
	const blank = pos => /^\s?$/.test(doc.textBetween(pos, pos + 1, '\n', '\ufffc'))
	while (from < to && blank(from)) from++
	while (to > from && blank(to - 1)) to--
	return from < to ? { from, to } : null
}

for (const button of document.querySelectorAll('[data-mark]')) {
	button.addEventListener('mousedown', event => event.preventDefault())
	button.addEventListener('click', () => applyMark(button.dataset.mark))
}

for (const [id, action] of [
	['picture-same-height', pictureSameHeight], ['picture-full-width', pictureFullWidth], ['picture-own-size', pictureOwnSize],
]) {
	$(id).addEventListener('mousedown', event => event.preventDefault()) // the cursor stays in the caption
	$(id).addEventListener('click', action)
}

$('smart-quotes').addEventListener('mousedown', event => event.preventDefault())
$('smart-quotes').addEventListener('click', toggleSmartQuotes)
$('smart-quotes-item').addEventListener('click', toggleSmartQuotes)
$('spellcheck-item').addEventListener('click', toggleSpellcheck)
showSmartQuotes()

$('footnote').addEventListener('click', addFootnote)

$('picture-file').addEventListener('change', async event => {
	for (const file of event.target.files) await addPicture(file)
	event.target.value = '' // so choosing the same file again still fires
})
$('pictures-file').addEventListener('change', async event => {
	const files = [...event.target.files]
	event.target.value = ''
	if (files.length) await addPicturesSideBySide(files)
})

$('senders').addEventListener('click', openSenders)
$('sender-add').addEventListener('click', () => {
	const count = document.querySelectorAll('#sender-rows .sender-row').length
	const row = senderRow({ name: '', color: NEW_SENDER_COLORS[count % NEW_SENDER_COLORS.length] })
	$('sender-rows').append(row)
	row.children[1].focus()
})
$('senders-cancel').addEventListener('click', () => $('senders-dialog').close(''))
$('senders-dialog').addEventListener('close', event => {
	if (event.target.returnValue === 'save') saveSenders()
})

$('import').addEventListener('click', () => $('import-file').click())
$('import-file').addEventListener('change', async event => {
	const [file] = event.target.files
	event.target.value = ''
	if (file) await importRtf(file)
})
$('import-report-close').addEventListener('click', () => showImportReport(null))

$('save').addEventListener('click', save)
$('print').addEventListener('click', printDocument)
for (const item of document.querySelectorAll('[data-export]')) {
	item.addEventListener('click', () => exportAs(item.dataset.export))
}
$('new').addEventListener('click', newFile)
$('open').addEventListener('click', showOpenDialog)
$('doc-name').addEventListener('focus', event => event.target.select())
$('doc-name').addEventListener('change', commitName)
$('doc-name').addEventListener('input', () => setDirty(dirty)) // a new document's tab title follows the name
$('doc-name').addEventListener('keydown', event => {
	if (event.key === 'Enter') {
		event.preventDefault()
		editor?.view.focus() // leaving the field commits the name
	} else if (event.key === 'Escape') {
		event.preventDefault()
		event.target.value = currentFile ? displayName() : ''
		editor?.view.focus()
	}
})

// Zoom (View menu, Ctrl+= / Ctrl+- / Ctrl+0, the status bar): the page only, not the toolbar,
// in the steps browsers use. Remembered in this browser.
const ZOOM_STEPS = [0.5, 0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3]
let zoom = 1

function applyZoom(value) {
	zoom = Math.min(ZOOM_STEPS.at(-1), Math.max(ZOOM_STEPS[0], Number(value) || 1))
	document.querySelector('.page').style.zoom = zoom
	$('status-zoom').textContent = `${Math.round(zoom * 100)}%`
	$('zoom-in').disabled = zoom >= ZOOM_STEPS.at(-1)
	$('zoom-out').disabled = zoom <= ZOOM_STEPS[0]
	remember('zoom', String(zoom))
}

function stepZoom(direction) {
	const next = direction > 0
		? ZOOM_STEPS.find(step => step > zoom + 0.001)
		: ZOOM_STEPS.findLast(step => step < zoom - 0.001)
	if (next) applyZoom(next)
}
$('zoom-in').addEventListener('click', () => stepZoom(1))
$('zoom-out').addEventListener('click', () => stepZoom(-1))
$('zoom-reset').addEventListener('click', () => applyZoom(1))
$('status-zoom').addEventListener('mousedown', event => event.preventDefault())
$('status-zoom').addEventListener('click', () => applyZoom(1))

document.addEventListener('keydown', event => {
	if (!(event.ctrlKey || event.metaKey) || event.altKey) return // (Ctrl+Alt+0 is the Body style)
	if (event.key.toLowerCase() === 's') {
		event.preventDefault()
		save()
	}
	if (event.key.toLowerCase() === 'o' && !event.shiftKey) {
		event.preventDefault()
		showOpenDialog()
	}
	if (event.key.toLowerCase() === 'p' && !event.shiftKey) {
		event.preventDefault() // the print view, rather than a printout of the editor itself
		printDocument()
	}
	// zoom the page rather than the whole window, as the browser would
	const zoomKey = { Equal: 1, NumpadAdd: 1, Minus: -1, NumpadSubtract: -1, Digit0: 0, Numpad0: 0 }[event.code]
	if (zoomKey === undefined || (zoomKey === 0 && event.shiftKey)) return
	event.preventDefault()
	if (zoomKey) stepZoom(zoomKey)
	else applyZoom(1)
})
window.addEventListener('beforeunload', event => {
	if (dirty) event.preventDefault()
})

applyZoom(recall('zoom') || 1)
await loadSenders()
const { files } = await listFiles()
if (files.length) {
	const last = recall('lastFile')
	await openFile(files.includes(last) ? last : files[0])
} else {
	newFile()
	say('No documents yet. Start writing, and give this one a name (top left) to save it.')
}
window.bookEditor = { get editor() { return editor }, addPicture, importRtf } // handy in the browser console
