import { Extension } from '@tiptap/core'
import { $, editor } from './common.js'

// ---------------------------------------------------------------- import notes
//
// The RTF importer leaves a note on any paragraph it could not match to a style
// (<p data-note="…">). The notes are listed beside the page until each paragraph is given
// a style or its note is dismissed. They are saved with the document, never exported.

export const Notes = Extension.create({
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

export function clearNotes(from, to) {
	const { state } = editor
	const tr = state.tr
	state.doc.nodesBetween(from, to, (node, pos) => {
		if (node.type.name === 'paragraph' && node.attrs.note) tr.setNodeAttribute(pos, 'note', null)
	})
	if (tr.docChanged) editor.view.dispatch(tr)
}

let problemsShown = ''
let importReport = null

export function refreshProblems() {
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
	$('problems').hidden = !noted.length && !importReport && $('problems-characters').hidden // (that one: characters.js)
}

export function showImportReport(report) {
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
