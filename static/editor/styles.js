import { Extension } from '@tiptap/core'
import { editor, say } from './common.js'
import { addFootnote, goToFootnote, inFootnote, noteAround } from './footnotes.js'
import { insertBox } from './boxes.js'
import { clearNotes } from './problems.js'

// Paragraph styles (Body, Chapter, Section: the Style picker; in a journal entry, Body, Header
// and Subheader), inline marks (bold, italic, inline code), and the keyboard shortcuts for those
// and for the Insert menu.

// Whether the selection is all paragraphs and headers of the text, or of one journal entry,
// which are what take a style.
export function canStyle() {
	const { $from, $to } = editor.state.selection
	const range = $from.blockRange($to)
	if (!range || !['doc', 'journal'].includes(range.parent.type.name)) return false
	for (let i = range.startIndex; i < range.endIndex; i++) {
		if (!['paragraph', 'heading'].includes(range.parent.child(i).type.name)) return false
	}
	return true
}

// The Style picker's styles. (The Insert menu's are INSERTS, in boxes.js.) label: what the
// status bar calls it; inEntry: what it is called in a journal entry, in the menu and the status
// bar; active: whether the cursor is in it; run: give the selection the style.
export const STYLES = {
	body: {
		label: 'Body',
		active: e => e.isActive('paragraph') && !e.isActive('message') && !e.isActive('suspectList'),
		run: e => e.chain().focus().setParagraph().run(),
	},
	chapter: {
		label: 'Chapter header',
		inEntry: 'Header',
		active: e => e.isActive('heading', { level: 1 }),
		run: e => e.chain().focus().toggleHeading({ level: 1 }).run(),
	},
	section: {
		label: 'Section header',
		inEntry: 'Subheader',
		active: e => e.isActive('heading', { level: 2 }),
		run: e => e.chain().focus().toggleHeading({ level: 2 }).run(),
	},
}

// Choosing a style for a paragraph (Body included) answers its note.
export function applyStyle(key) {
	// Text in a box stays in it (see "boxes").
	if (!canStyle()) return say(inFootnote()
		? 'A footnote has no other styles. To remove it, delete its number in the text.'
		: 'Styles are for body text, headers and journal entries. Text in a box stays there: cut and paste to move it out.'), false
	const { from, to } = editor.state.selection
	clearNotes(from, to)
	return STYLES[key].run(editor)
}

// Shortcuts for the styles (Ctrl+Alt+0, 1, 2) and the boxes (Ctrl+Shift+C, E and J). TipTap has
// its own Ctrl+Alt+0, 1, 2 and C; ours keep styles out of boxes (see applyStyle).
export const StyleShortcuts = Extension.create({
	name: 'styleShortcuts',
	priority: 1000,
	addKeyboardShortcuts() {
		return {
			'Mod-Alt-0': () => (applyStyle('body'), true),
			// TipTap has its own for these three; ours keep styles out of boxes, and make C insert one
			'Mod-Alt-1': () => (applyStyle('chapter'), true),
			'Mod-Alt-2': () => (applyStyle('section'), true),
			'Mod-Shift-c': () => (insertBox('code'), true),
			'Mod-Shift-e': () => (insertBox('message'), true),
			'Mod-Shift-j': () => (insertBox('journal'), true),
			'Mod-Alt-c': () => true, // (not TipTap's, which would turn a paragraph into a code block, boxes or no)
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
