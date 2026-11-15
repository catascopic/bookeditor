import { Extension, Node } from '@tiptap/core'
import { CodeBlock } from '@tiptap/extension-code-block'
import { Selection, TextSelection } from '@tiptap/pm/state'
import { $, editor, newBlockRange, say } from './common.js'
import { inFootnote } from './footnotes.js'

// Emails, journal entries and code blocks: boxes in the text (see "boxes" below), and the
// Insert menu, which adds them, pictures and dinkuses (see INSERTS, at the end).

// A code block is TipTap's, which holds only text; this one holds footnote markers too.
export const Code = CodeBlock.extend({ content: '(text | footnoteRef)*' })

export const Journal = Node.create({
	name: 'journal',
	group: 'block',
	content: 'paragraph+',
	defining: true,
	parseHTML: () => [{ tag: 'div.journal' }],
	renderHTML: () => ['div', { class: 'journal' }, 0],
})

// From/To are single lines of plain text. Enter or Tab moves to the next part of the email.
export function emailField(name, cssClass) {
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

export const Email = Node.create({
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

export function insertBox(kind) {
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
		paras = picked.map(p => paragraph.create({ ...p.attrs, note: null }, p.content)) // which answers any import note
		;({ start: from, end: to } = range)
	} else {
		;({ from, to } = newBlockRange(state.selection))
		paras = [paragraph.create()]
	}
	const box = kind === 'email' ? email.create(null, [emailFrom.create(), emailTo.create(), ...paras])
		: kind === 'journal' ? journal.create(null, paras)
		: codeBlock.create(null, codeContent(paras))
	return editor.chain().focus().command(({ tr }) => {
		tr.replaceWith(from, to, box)
		tr.setSelection(TextSelection.create(tr.doc, from + (kind === 'code' ? 1 : 2))) // in From, the first line, or the code
		tr.scrollIntoView()
		return true
	}).run()
}

// The paragraphs' text, a line each, as the content of a code block: no formatting, but
// footnote markers stay.
function codeContent(paras) {
	const { schema } = editor.state
	const out = []
	paras.forEach((para, index) => {
		if (index) out.push(schema.text('\n'))
		para.forEach(child => {
			if (child.isText) out.push(schema.text(child.text))
			else if (child.type.name === 'footnoteRef') out.push(child)
		})
	})
	return out
}

// The edges of a box are firm: Backspace and Delete never merge its text with the text
// outside, nor pull a paragraph out of it. Next to a box, an empty paragraph goes, and any
// other Backspace steps into the box. A box itself goes once it is empty.
export const BoxEdges = Extension.create({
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

// ---------------------------------------------------------------- the Insert menu
//
// What its items add (all but Footnote: see footnotes.js). label: what the status bar calls
// the block the cursor is in; active: whether it is in one; run: add one.

export const INSERTS = {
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

export function insert(key) {
	if (inFootnote()) return say('Pictures and dinkuses go in the text, not in a footnote.'), false
	return INSERTS[key].run(editor)
}
