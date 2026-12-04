import { Editor } from '@tiptap/core'
import { StarterKit } from '@tiptap/starter-kit'
import { Selection } from '@tiptap/pm/state'
import { $, api, docId, editor, formatWhen, remember, say, setDocId, setEditor, setPictureVersion, setUrl } from './common.js'
import { Dinkus, KeepTogether, Typing, applySpellcheck, typeQuote } from './typing.js'
import { Footnote, FootnoteKeeper, FootnoteRef, Footnotes, footnotesKey, goToFootnote, idAfter, inFootnote } from './footnotes.js'
import { BOX_LINES, BoxDecorations, BoxEdges, Code, Journal, Message, Suspect, SuspectList } from './boxes.js'
import { Notes, refreshProblems, showImportReport } from './problems.js'
import { StyleShortcuts } from './styles.js'
import { SenderColors, setSenders, splitSenders, withSenders } from './senders.js'
import { Figure, FigureRow, addPicture, pictureFiles } from './pictures.js'
import { refreshToolbar } from './toolbar.js'
import { checkImported, refreshCharacters } from './characters.js'
import { FindHighlights, refreshFind } from './find.js'

// The open document: its editor, and the File menu (new, open, save, rename, print, export,
// import). Built-in TipTap pieces cover paragraph (body), heading 1/2 (document/section),
// horizontal rule (dinkus), code block, bold, italic and inline code; the rest of the
// document's shapes are defined in the other modules.

export let currentName = null // the open document's name, or null for a new one not yet named and saved
export let dirty = false // whether there are changes not yet on disk
export let viewing = null // an earlier version of the document on show, read-only ({ id, date, message }), if any

// The editor for a document: its text as it is, or given version, an earlier one only to read.
function createEditor(html, version = null) {
	if (editor) editor.destroy()
	$('compare-view').hidden = true // (a comparison on show was of what this replaces)
	document.body.classList.remove('comparing')
	viewing = version
	setUrl({ doc: currentName !== null ? docId : null, version: version?.id ?? null, compare: null, as: null })
	setPictureVersion(version?.id ?? null)
	document.body.classList.toggle('viewing-version', Boolean(version))
	$('version-banner').hidden = !version
	if (version) $('version-banner-text').textContent = `The version of ${formatWhen(version.date)}${noteOf(version, ': \u201c', '\u201d')}. Only to read.`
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
				codeBlock: false, // replaced by Code, which can hold footnotes
				// No "gap cursor" (the horizontal one ProseMirror shows between two boxes): every box
				// can be entered and left as text, and Enter on an empty last line leaves one.
				gapcursor: false,
			}),
			BoxEdges,
			Code,
			Dinkus,
			Typing,
			KeepTogether,
			...BOX_LINES,
			Journal,
			Message,
			SuspectList,
			Suspect,
			BoxDecorations,
			StyleShortcuts,
			Notes,
			SenderColors,
			Figure,
			FigureRow,
			FootnoteRef,
			Footnote,
			Footnotes,
			FootnoteKeeper,
			FindHighlights,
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
		editable: !version,
		onUpdate: () => setDirty(true),
		onTransaction: ({ transaction }) => {
			refreshToolbar()
			refreshProblems()
			refreshCharacters()
			refreshFind(transaction)
		},
	}))
	// The document goes in once the editor is built. Given to it as its content, the document would
	// first be drawn without the picture view, and each picture fetched from a path that isn't there.
	// The cursor goes to the very start, and at once (TipTap's focus('start') waits for the next frame).
	// Spaces are kept as the file has them (two after a sentence stay two), not run together as HTML would.
	editor.chain().setMeta('addToHistory', false).setContent(html, false, { preserveWhitespace: true })
		.command(({ tr }) => tr.setSelection(Selection.atStart(tr.doc))).run()
	editor.view.focus()
	document.querySelector('main').scrollTop = 0 // a document opens at its beginning, cursor and page together
	// number the footnotes of the document as loaded (not an edit: it can't be undone, and isn't unsaved)
	editor.view.dispatch(editor.state.tr.setMeta(footnotesKey, true).setMeta('addToHistory', false))
	applySpellcheck()
	clearTimeout(timer)
	timer = firstUnsaved = null
	edits = savedEdits = 0
	failed = null
	setDirty(false)
	refreshToolbar()
	refreshProblems()
	refreshCharacters(true)
	refreshFind()
}

// ---- saving
//
// A document saves itself: AUTOSAVE.delay after the last change, or if the changes don't stop,
// AUTOSAVE.maxWait after the first one not yet saved. It is also saved straight away before
// another document is opened, and when the page is hidden (another tab, the window minimized)
// or closed. A new document is saved once it has a name. Save (Ctrl+S) saves straight away.
//
// Changes are counted rather than just noted, so that typing while a save is on its way to the
// server is never taken to be in it: a save covers the changes made before it was sent.

export const AUTOSAVE = { delay: 2000, maxWait: 30000, retry: 10000 } // ms; a delay of 0 turns it off (the smoke test does)
let edits = 0 // changes made to the open document since it was opened
let savedEdits = 0 // how many of them are on disk
let firstUnsaved = null // when the first change not yet saved was made
let timer = null // the autosave waiting to happen, if any
let saving = null // the save on its way to the server, if any
let failed = null // why the last save failed, until one works

// Note a change (true), or that everything is saved (false), and show it.
export function setDirty(changed) {
	if (changed && viewing) return // (nothing done to an earlier version on show is saved)
	if (changed) edits++
	else savedEdits = edits
	refreshDirty()
	if (changed) scheduleAutosave()
}

function refreshDirty() {
	dirty = edits !== savedEdits
	if (!dirty) firstUnsaved = null
	showStatus()
}

// The status bar: the document's name, and whether it is saved.
export function showStatus() {
	$('status-file').textContent = currentName === null
		? 'Not saved yet: give it a name'
		: viewing ? `${currentName} \u00b7 the version of ${formatWhen(viewing.date)}`
		: currentName + (failed && dirty ? ' \u00b7 Not saved' : saving || dirty ? ' \u00b7 Saving\u2026' : ' \u00b7 All changes saved')
	$('status-file').classList.toggle('error', Boolean(failed && dirty))
	document.title = (dirty ? '\u2022 ' : '') + (displayName() || 'Untitled')
}

function scheduleAutosave() {
	clearTimeout(timer)
	timer = null
	if (currentName === null || !dirty || !AUTOSAVE.delay) return
	firstUnsaved ??= Date.now()
	const wait = Math.min(AUTOSAVE.delay, firstUnsaved + AUTOSAVE.maxWait - Date.now())
	timer = setTimeout(autosaveNow, Math.max(0, wait))
}

async function autosaveNow() {
	clearTimeout(timer)
	timer = null
	if (currentName === null || !dirty) return
	if (await writeDocument()) {
		if (dirty) scheduleAutosave() // changes made while it was saving
	} else if (failed?.status !== 400 && AUTOSAVE.delay) {
		timer = setTimeout(autosaveNow, AUTOSAVE.retry) // the server may be back by then; a refusal waits for the next change
	}
}

// Write the open document (a saved one) to disk: one save at a time, then whatever is still unsaved.
async function writeDocument() {
	while (saving) await saving.catch(() => {})
	if (!dirty || viewing) return true // (an earlier version on show is never written over the document)
	const id = docId, sent = edits
	saving = api('PUT', `/api/doc/${id}`, withSenders(editor.getHTML()))
	showStatus()
	try {
		await saving
		if (id === docId) {
			savedEdits = Math.max(savedEdits, sent)
			failed = null
		}
		return true
	} catch (error) {
		if (id === docId) {
			failed = error
			say(`Could not save ${currentName}: ${error.message}. ` +
				(error.status === 400 ? 'Your changes are still here; it will try again after the next one.' : 'It will try again shortly.'), true)
		}
		return false
	} finally {
		saving = null
		if (id === docId) refreshDirty()
	}
}

// Put the document's latest changes on disk now (before comparing it with a version, say).
export async function saveNow() {
	clearTimeout(timer)
	timer = null
	return currentName === null || writeDocument()
}

// Before the editor leaves this document for another: save it, and say whether to go on.
export async function readyToLeave() {
	clearTimeout(timer)
	timer = null
	if (!dirty) return true
	if (currentName === null) return confirm("This document has no name yet, so it isn't saved. Discard it?")
	if (await writeDocument()) return true
	return confirm(`${currentName} could not be saved (${failed?.message}). Leave it anyway, and lose the latest changes?`)
}

// The page is going out of sight: save now rather than in a moment.
export function savePageHidden() {
	if (dirty && currentName !== null && AUTOSAVE.delay) autosaveNow()
}

// The page is closing, so there is no waiting for a reply: the save is sent to go on regardless
// (keepalive, which a browser allows for a request up to 64 KB). Whether to warn about leaving:
// only when the changes can't be sent that way.
export function saveOnClosing() {
	if (!dirty) return false
	if (currentName === null) return true
	const text = withSenders(editor.getHTML())
	if (new Blob([text]).size > 60000) return true
	const sent = edits
	fetch(`/api/doc/${docId}`, { method: 'PUT', body: text, keepalive: true })
		.then(response => { if (response.ok) savedEdits = Math.max(savedEdits, sent) }, () => {})
	return false
}

export async function listFiles() {
	return (await api('GET', '/api/files')).json() // { documents: [{ id, name }], folder }
}

// A new document's ID, from the server (which writes nothing until the document is saved).
async function newDocId() {
	return (await (await api('POST', '/api/new')).json()).id
}

export async function openFile({ id, name }) {
	const { senders, html } = splitSenders(await (await api('GET', `/api/doc/${id}`)).text())
	setSenders(senders)
	showImportReport(null)
	setDocId(id)
	currentName = name
	$('doc-name').value = name
	createEditor(html)
	remember('lastDocument', id)
	say(`Opened ${name}`)
}

// ---- the name field (top left): the document's name, edited in place
//
// A saved document's name is only for showing: renaming it moves nothing (its folder is named by
// its ID). A new document isn't saved until it has a name: giving it one saves it, and so does
// Save once it has one.

const NAME_OK = /^[\w\- .()]+$/
const asName = text => text.trim().replace(/\.html$/i, '')

export function displayName() {
	return currentName ?? asName($('doc-name').value)
}

function nameIsUsable(name) {
	if (!name) return say('A document needs a name.', true), false
	if (!NAME_OK.test(name)) return say('Use only letters, numbers, spaces, and - _ . ( ) in a name.', true), false
	return true
}

export async function commitName() {
	const field = $('doc-name')
	const name = asName(field.value)
	if (currentName === null) {
		if (name) await save()
		return showStatus()
	}
	const old = displayName()
	if (name === old || !nameIsUsable(name)) return (field.value = old)
	try {
		await api('POST', `/api/rename/${docId}?to=${encodeURIComponent(name)}`)
	} catch (error) {
		say(error.status === 409 ? `There is already a document called \u201c${name}\u201d.` : `Could not rename: ${error.message}`, true)
		field.value = old
		return
	}
	currentName = name
	field.value = name
	showStatus()
	say(`Renamed to ${name}`)
}

// Save straight away (Save, Ctrl+S; and before printing or exporting).
export async function save() {
	if (!editor) return false
	if (currentName === null) return saveNew()
	clearTimeout(timer)
	timer = null
	const saved = await writeDocument()
	if (saved) say(`Saved ${new Date().toLocaleTimeString()}`)
	return saved
}

// ---- versions (Save version, Ctrl+S)
//
// A version is the document as it is on disk, kept with a note: the document is saved first, then
// the server commits its folder (see bookdoc/versions.py). A new document needs a name first.

export async function showVersionDialog() {
	if (!editor) return
	if (viewing) return say('This is an earlier version, only to read. Go back to the current text to save a version of it.')
	if (currentName === null && !(await saveNew())) return
	$('version-message').value = ''
	$('version-dialog').showModal()
	$('version-message').focus()
}

export async function saveVersion() {
	const message = $('version-message').value.trim()
	clearTimeout(timer)
	timer = null
	if (!(await writeDocument())) return false
	try {
		const result = await (await api('POST', `/api/version/${docId}`, JSON.stringify({ message }))).json()
		say(result.unchanged
			? 'Nothing has changed since the last version, so there was no new one to save.'
			: `Saved a version of ${currentName}` + (message ? `: \u201c${result.version.message}\u201d` : ''))
		return true
	} catch (error) {
		say(`Could not save a version: ${error.message}`, true)
		return false
	}
}

// A version's note, between before and after, or nothing for one saved without a note.
export const noteOf = (version, before = '', after = '') =>
	version.message && version.message !== 'Saved version' ? before + version.message + after : ''

// Show an earlier version of the open document in place of its text, only to read. The text as it
// is now is saved first: it is what comes back with Back to the current text.
export async function showVersion(version) {
	clearTimeout(timer)
	timer = null
	if (!viewing && !(await writeDocument())) return false
	let text
	try {
		text = await (await api('GET', `/api/version/${docId}/${version.id}`)).text()
	} catch (error) {
		say(`Could not open that version: ${error.message}`, true)
		return false
	}
	const { senders, html } = splitSenders(text)
	setSenders(senders)
	createEditor(html, version)
	say('An earlier version, only to read: restore it, or go back to the current text.')
	return true
}

export async function leaveVersion() {
	await openFile({ id: docId, name: currentName })
}

// Make the version on show the document's text again (the server keeps the text as it was as a
// version first, so nothing is lost), and carry on editing it.
export async function restoreVersion() {
	const version = viewing
	if (!version) return false
	try {
		await api('POST', `/api/restore/${docId}/${version.id}`)
	} catch (error) {
		say(`Could not restore that version: ${error.message}`, true)
		return false
	}
	await openFile({ id: docId, name: currentName })
	say(`Restored the version of ${formatWhen(version.date)}. The text as it was before is kept in History.`)
	return true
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
	view.location = `/print/${docId}`
	say('Print view opened. To make a PDF, choose Save as PDF in the print dialog.')
}

// What the Save dialog offers for each format (the server makes the files: EXPORTS in app.py,
// whose media types these must match).
const EXPORTS = {
	html: { ext: '.html', type: 'text/html', description: 'Web page' },
	docx: { ext: '.docx', type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', description: 'Word document' },
	rtf: { ext: '.rtf', type: 'application/rtf', description: 'Rich Text Format' },
	md: { ext: '.md', type: 'text/markdown', description: 'Markdown' },
}

// Export: ask where to put the file (the browser's Save dialog, which remembers the folder
// used last time), save the document, have the server make the file, and write it there.
// A browser without the dialog (Firefox) downloads the file instead.
export async function exportAs(format) {
	const { ext, type, description } = EXPORTS[format]
	if (currentName === null) return save() // which asks for a name first
	const suggestedName = currentName + ext
	let target = null
	if (window.showSaveFilePicker) {
		try {
			// asked first, while this still counts as the user's click: only then may the dialog open
			target = await window.showSaveFilePicker({
				id: `export-${format}`, suggestedName, types: [{ description, accept: { [type]: [ext] } }],
			})
		} catch (error) {
			if (error.name === 'AbortError') return say('Export canceled')
			target = null // the dialog isn't allowed here after all: download instead
		}
	}
	if (!(await save())) return
	try {
		const file = await (await api('POST', `/api/export/${docId}?format=${format}`)).blob()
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
		await api('PUT', `/api/doc/${docId}?new=1&name=${encodeURIComponent(name)}`, withSenders(editor.getHTML()))
	} catch (error) {
		say(error.status === 409
			? `There is already a document called \u201c${name}\u201d. Choose another name.`
			: `Save failed: ${error.message}`, true)
		field.focus()
		field.select()
		return false
	}
	currentName = name
	field.value = name
	remember('lastDocument', docId)
	setUrl({ doc: docId })
	setDirty(false)
	say(`Saved as ${name}. From now on it saves itself as you go.`)
	return true
}

// New: an empty document straight away, "Untitled" until it is given a name (which saves it).
// It starts with the sender colors of the document that was open, so a new document matches it.
// (New, Open and Import RTF each say whether the editor went to another document. ready: the
// document being left is saved, or let go, already: see routes.js.)
export async function newFile(ready = false) {
	if (!ready && !(await readyToLeave())) return false
	setDocId(await newDocId())
	currentName = null
	showImportReport(null)
	$('doc-name').value = ''
	createEditor('<p></p>')
	editor.view.focus() // straight into the text (TipTap's own focus waits for the next frame)
	say('New document. Give it a name, top left, to save it.')
	return true
}

// Open: the documents in the folder, with a box to narrow them down by name. choose opens the
// one chosen (going there: see routes.js).
export async function showOpenDialog(choose = chooseFile) {
	const { documents, folder } = await listFiles()
	const fill = () => {
		const wanted = $('open-filter').value.trim().toLowerCase()
		const shown = documents.filter(doc => doc.name.toLowerCase().includes(wanted))
		$('open-list').replaceChildren(...shown.map((doc, index) => {
			const button = Object.assign(document.createElement('button'), {
				type: 'button', textContent: doc.name,
				className: (currentName !== null && doc.id === docId ? 'current ' : '') + (index === 0 && wanted ? 'first' : ''),
			})
			button.addEventListener('click', () => choose(doc))
			const item = document.createElement('li')
			item.append(button)
			return item
		}))
		if (!shown.length) {
			const item = Object.assign(document.createElement('li'), { className: 'empty', textContent: documents.length ? 'No document has that in its name.' : 'No documents yet.' })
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
		if (first) choose(first)
	}
	fill()
	$('open-dialog').showModal()
	$('open-filter').focus()
}

export async function chooseFile(doc, ready = false) {
	$('open-dialog').close()
	if (currentName !== null && doc.id === docId) return editor?.view.focus(), false
	if (!ready && !(await readyToLeave())) return false
	await openFile(doc)
	return true
}

// Import RTF: the document read into the editor's blocks by the server, with its report (see
// problems.js). Not on disk until saved, under the RTF's name unless it is changed first.
export async function importRtf(file, ready = false) {
	if (!ready && !(await readyToLeave())) return false
	const name = file.name.replace(/\.rtf$/i, '')
	let result, id
	try {
		id = await newDocId() // its pictures go in the folder of the document it is to become
		result = await (await api('POST', `/api/import?doc=${id}&name=${encodeURIComponent(name)}`, file)).json()
	} catch (error) {
		say(`Could not import ${file.name}: ${error.message}`, true)
		return false
	}
	setDocId(id)
	currentName = null
	setSenders([]) // an imported document starts with no colors: import them from a document that has them
	$('doc-name').value = name
	createEditor(result.html)
	setDirty(true)
	showImportReport(result.report)
	checkImported()
	say(`Imported ${file.name}. Not saved yet: check its name, top left, then save.`)
	return true
}
