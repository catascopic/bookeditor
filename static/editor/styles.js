import { Extension } from '@tiptap/core'
import { $, editor, say } from './common.js'
import { addFootnote, goToFootnote, inFootnote, noteAround } from './footnotes.js'
import { insertBox } from './boxes.js'
import { clearNotes } from './problems.js'

// Paragraph styles (Body, Chapter, Section: the Style picker), inline marks (bold, italic,
// inline code), and the keyboard shortcuts for those and for the Insert menu.

// Whether the selection is all top-level paragraphs and headers, which are what take a style.
export function canStyle() {
	const { from, to } = editor.state.selection
	let ok = true
	editor.state.doc.nodesBetween(from, to, (node, pos, parent) => {
		if (parent.type.name === 'doc' && node.type.name !== 'paragraph' && node.type.name !== 'heading') ok = false
		return false // the top-level blocks are all that matter
	})
	return ok
}

export const BLOCKS = {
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

// Choosing a style for a paragraph (Body included) answers its note.
export function applyStyle(key) {
	// Text in a box stays in it (see "boxes").
	if (!canStyle()) return say(inFootnote()
		? 'A footnote has no other styles. To remove it, delete its number in the text.'
		: 'Styles are for body text and headers. Text in a box stays there: cut and paste to move it out.'), false
	const { from, to } = editor.state.selection
	clearNotes(from, to)
	return BLOCKS[key].run(editor)
}

// Shortcuts for the styles and boxes. TipTap has its own Ctrl+Alt+0, 1, 2 and C; ours keep
// styles out of boxes (see applyStyle), and C inserts a code block rather than converting.
export const StyleShortcuts = Extension.create({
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
// Bold, italic and inline code, from the buttons and Ctrl+B, Ctrl+I and Ctrl+E.
// - Spaces at either end of the selection are left out, so a double-clicked word (which on
//   Windows takes the space after it too) is formatted without its space.
// - Bold and italic can't sit inside inline code, so applying one there takes the code off first.
export function applyMark(mark) {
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
