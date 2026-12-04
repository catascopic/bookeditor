import { $, editor } from './common.js'
import { canAddFootnote, inFootnote } from './footnotes.js'
import { STYLES, canStyle } from './styles.js'
import { INSERTS, refreshEntryTools } from './boxes.js'
import { refreshPictureTools } from './pictures.js'

// The toolbar and status bar, kept in step with where the cursor is (after every change).
export function refreshToolbar() {
	if (!editor) return
	// In a journal entry, Chapter and Section are its Header and Subheader.
	const inEntry = editor.isActive('journal')
	let box = '', style = ''
	let currentItem = null
	for (const button of document.querySelectorAll('[data-block]')) {
		const kind = STYLES[button.dataset.block]
		const block = kind || INSERTS[button.dataset.block]
		if (kind) button.firstChild.textContent = (inEntry && kind.inEntry) || button.dataset.name
		const active = block.active(editor)
		button.classList.toggle('active', active)
		if (!active) continue
		if (kind) {
			style = (inEntry && kind.inEntry) || kind.label
			currentItem = button
		} else box = block.label
	}
	// the box the cursor is in, and the style in it, if it has one
	let current = box && style ? `${box} · ${style}` : box || style
	// A note's paragraphs count as body text above, but a footnote has no styles of its own.
	if (inFootnote()) [current, currentItem] = ['Footnote', null]
	// The style button names the style the cursor is in, drawn in that style's own font.
	const look = currentItem ? getComputedStyle(currentItem) : null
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
	refreshEntryTools()
	$('footnote').disabled = !canAddFootnote()
	$('style-button').disabled = !canStyle()
	$('status-block').textContent = current
	// the whole document's words, and the selection's too while there is one
	const { from, to, empty } = editor.state.selection
	const all = `${countWords(editor.getText()).toLocaleString()} words`
	const picked = empty ? 0 : countWords(editor.state.doc.textBetween(from, to, ' ', ''))
	$('status-words').textContent = picked ? `${all} · ${picked.toLocaleString()} selected` : all
}

// words are what lies between spaces (footnote numbers count as nothing)
const countWords = text => text.split(/\s+/).filter(Boolean).length
