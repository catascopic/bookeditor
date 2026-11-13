import { Editor } from '@tiptap/core'
import { StarterKit } from '@tiptap/starter-kit'
import { $, api, editor, remember, say, setEditor } from './common.js'
import { Dinkus, KeepTogether, Typing, applySpellcheck, typeQuote } from './typing.js'
import { Footnote, FootnoteKeeper, FootnoteRef, Footnotes, footnotesKey, goToFootnote, idAfter, inFootnote } from './footnotes.js'
import { BoxEdges, Email, Journal, emailField } from './boxes.js'
import { Notes, refreshProblems, showImportReport } from './problems.js'
import { StyleShortcuts } from './styles.js'
import { SenderColors, setSenders, splitSenders, withSenders } from './senders.js'
import { Figure, FigureRow, addPicture, pictureFiles } from './pictures.js'
import { refreshToolbar } from './toolbar.js'

// The open document: its editor, and the File menu (new, open, save, rename, print, export,
// import). Built-in TipTap pieces cover paragraph (body), heading 1/2 (chapter/section),
// horizontal rule (dinkus), code block, bold, italic and inline code; the rest of the
// document's shapes are defined in the other modules.

export let currentFile = null // the document's file in the folder, or null for a new one not yet named and saved
export let dirty = false

function createEditor(html) {
	if (editor) editor.destroy()
	// A fresh editor per document, so Undo can never reach back into the previous one.
	setEditor(new Editor({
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
	}))
	// number the footnotes of the document as loaded (not an edit: it can't be undone, and isn't unsaved)
	editor.view.dispatch(editor.state.tr.setMeta(footnotesKey, true).setMeta('addToHistory', false))
	applySpellcheck()
	setDirty(false)
	refreshToolbar()
	refreshProblems()
}

export function setDirty(value) {
	dirty = value
	$('status-file').textContent = currentFile
		? currentFile + (dirty ? ' (unsaved changes)' : '')
		: 'Not saved yet: give it a name'
	document.title = (dirty ? '• ' : '') + (displayName() || 'Untitled')
}

export async function listFiles() {
	return (await api('GET', '/api/files')).json() // { files, folder }
}

export async function openFile(name) {
	const { senders, html } = splitSenders(await (await api('GET', `/api/doc/${encodeURIComponent(name)}`)).text())
	setSenders(senders)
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

export function displayName() {
	return currentFile ? currentFile.replace(/\.html$/i, '') : asName($('doc-name').value)
}

function nameIsUsable(name) {
	if (!name) return say('A document needs a name.', true), false
	if (!NAME_OK.test(name)) return say('Use only letters, numbers, spaces, and - _ . ( ) in a name.', true), false
	return true
}

export async function commitName() {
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
		say(error.status === 409 ? `There is already a document called \u201c${name}\u201d.` : `Could not rename: ${error.message}`, true)
		field.value = old
		return
	}
	currentFile = name + '.html'
	field.value = name
	remember('lastFile', currentFile)
	setDirty(dirty)
	say(`Renamed to ${name}`)
}

export async function save() {
	if (!editor) return false
	if (!currentFile) return saveNew()
	try {
		await api('PUT', `/api/doc/${encodeURIComponent(currentFile)}`, withSenders(editor.getHTML()))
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
export async function printDocument() {
	// the tab is opened now, while this still counts as the user's click: later, it would be a pop-up
	const view = window.open('about:blank', '_blank')
	if (!(await save())) return view?.close()
	if (!view) return say('The print view was blocked. Allow pop-ups for this page, then try again.', true)
	view.location = `/print/${encodeURIComponent(currentFile)}`
	say('Print view opened. To make a PDF, choose Save as PDF in the print dialog.')
}

// What the Save dialog offers for each format (the server makes the files: EXPORTS in app.py,
// whose media types these must match).
const EXPORTS = {
	html: { ext: '.html', type: 'text/html', description: 'Web page' },
	docx: { ext: '.docx', type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', description: 'Word document' },
	rtf: { ext: '.rtf', type: 'application/rtf', description: 'Rich Text Format' },
}

// Export: ask where to put the file (the browser's Save dialog, which remembers the folder
// used last time), save the document, have the server make the file, and write it there.
// A browser without the dialog (Firefox) downloads the file instead.
export async function exportAs(format) {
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
		await api('PUT', `/api/doc/${encodeURIComponent(name + '.html')}?new=1`, withSenders(editor.getHTML()))
	} catch (error) {
		say(error.status === 409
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
// It starts with the sender colours of the document that was open, so a new chapter matches it.
export function newFile() {
	if (dirty && !confirm('Discard unsaved changes?')) return
	currentFile = null
	showImportReport(null)
	$('doc-name').value = ''
	createEditor('<p></p>')
	editor.view.focus() // straight into the text (TipTap's own focus waits for the next frame)
	say('New document. Give it a name, top left, to save it.')
}

// Open: the documents in the folder, with a box to narrow them down by name.
export async function showOpenDialog() {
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

// Import RTF: the chapter read into the editor's blocks by the server, with its report (see
// problems.js). Not on disk until saved, under the RTF's name unless it is changed first.
export async function importRtf(file) {
	if (dirty && !confirm('Discard unsaved changes?')) return
	const name = file.name.replace(/\.rtf$/i, '')
	let result
	try {
		result = await (await api('POST', `/api/import?name=${encodeURIComponent(name)}`, file)).json()
	} catch (error) {
		return say(`Could not import ${file.name}: ${error.message}`, true)
	}
	currentFile = null
	setSenders([]) // an imported chapter starts with no colours: import them from a chapter that has them
	$('doc-name').value = name
	createEditor(result.html)
	setDirty(true)
	showImportReport(result.report)
	say(`Imported ${file.name}. Not saved yet: check its name, top left, then save.`)
}
