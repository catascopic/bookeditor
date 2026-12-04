import { Extension, Node } from '@tiptap/core'
import { Plugin, PluginKey, TextSelection } from '@tiptap/pm/state'
import { editor } from './common.js'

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
export const idAfter = (prefix, value) => (value?.startsWith(prefix) && value.slice(prefix.length)) || null
// The id and number are written into the HTML by renderHTML itself, not as attributes of their own.
const footnoteAttributes = idOf => ({
	id: { default: null, parseHTML: idOf, renderHTML: () => ({}) },
	number: { default: null, parseHTML: () => null, renderHTML: () => ({}) },
})

export const FootnoteRef = Node.create({
	name: 'footnoteRef',
	group: 'inline',
	inline: true,
	atom: true,
	addAttributes: () => footnoteAttributes(element => idAfter('fnref-', element.querySelector('a')?.id)),
	parseHTML: () => [{ tag: 'sup.fnref' }],
	renderHTML: ({ node }) => ['sup', { class: 'fnref' },
		['a', { id: `fnref-${node.attrs.id}`, href: `#fn-${node.attrs.id}` }, String(node.attrs.number ?? '?')]],
	renderText: () => '', // the numbers aren't words
	// A click just after a marker at the end of a line: Chrome puts the cursor before the marker
	// (it can't be edited, so the browser goes back to the text it can), though the place
	// clicked is after it, where the arrow keys can go. Put the cursor where the click was.
	addProseMirrorPlugins() {
		return [new Plugin({
			props: {
				handleDOMEvents: {
					click: (view, event) => {
						if (event.detail !== 1 || event.shiftKey || event.target.closest?.('sup.fnref')) return false
						setTimeout(() => {
							const { selection, doc } = view.state
							const clicked = view.posAtCoords({ left: event.clientX, top: event.clientY })
							if (!selection.empty || !clicked || clicked.pos !== selection.from + 1) return
							if (doc.resolve(clicked.pos).nodeBefore?.type.name !== 'footnoteRef') return
							view.dispatch(view.state.tr.setSelection(TextSelection.create(doc, clicked.pos)))
						})
						return false
					},
				},
			},
		})]
	},
})

export const Footnote = Node.create({
	name: 'footnote',
	content: 'paragraph+',
	defining: true,
	isolating: true,
	addAttributes: () => footnoteAttributes(element => idAfter('fn-', element.id)),
	// .footnote-text is a <div> of paragraphs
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
	// StyleShortcuts). A note is never split in two or joined to its neighbors; to remove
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

export const Footnotes = Node.create({
	name: 'footnotes',
	group: 'block',
	content: 'footnote+',
	isolating: true,
	selectable: false,
	parseHTML: () => [{ tag: 'div.footnotes' }],
	renderHTML: () => ['div', { class: 'footnotes' }, 0],
})

export const footnotesKey = new PluginKey('footnotes')

export const FootnoteKeeper = Extension.create({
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
export function goToFootnote(type, id) {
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
export function noteAround($pos) {
	for (let depth = $pos.depth; depth > 0; depth--) {
		if ($pos.node(depth).type.name === 'footnote') return { node: $pos.node(depth), depth }
	}
	return null
}

export const inFootnote = () => !!editor && !!noteAround(editor.state.selection.$from)

// Footnotes go in body text, headers, boxes and captions, but not in a note, a message's From or
// To, or a suspect's name (which are plain text: see boxes.js).
export function canAddFootnote() {
	const { $to } = editor.state.selection
	return !inFootnote() && $to.parent.canReplaceWith($to.index(), $to.index(), editor.schema.nodes.footnoteRef)
}

// A new footnote just after the cursor (or after the selected text), then on to its note to type it.
export function addFootnote() {
	if (!editor || !canAddFootnote()) return false
	const id = newFootnoteId()
	editor.chain().focus().insertContentAt(editor.state.selection.to, { type: 'footnoteRef', attrs: { id } }).run()
	return goToFootnote('footnote', id)
}
