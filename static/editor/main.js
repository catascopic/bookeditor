import { $, docId, editor, recall, remember, say } from './common.js'
import { changeCase, showSmartQuotes, toggleSmartQuotes, toggleSpellcheck } from './typing.js'
import { addFootnote } from './footnotes.js'
import { showImportReport } from './problems.js'
import { applyMark, applyStyle } from './styles.js'
import { insert, loadEntryStyles } from './boxes.js'
import { NEW_SENDER_COLORS, applyImport, getSenders, openSenders, saveSenders, senderRow, showImportChoices } from './senders.js'
import { addPicture, addPicturesSideBySide, pictureFullWidth, pictureOwnSize, pictureSameHeight } from './pictures.js'
import { AUTOSAVE, commitName, currentName, exportAs, importRtf, listFiles, newFile, openFile, printDocument, save, saveOnClosing, savePageHidden, saveVersion, setDirty, showOpenDialog, showStatus, showVersionDialog, leaveVersion, restoreVersion, viewing } from './documents.js'
import { showHistory } from './history.js'
import { closeComparison, compareAs } from './compare.js'
import { goBack, goToComparison, goToDocument, goToImport, goToNew, showAddress } from './routes.js'
import { closeCharacters, findCharacters, showCharacters } from './characters.js'
import { findMatches, openFind } from './find.js'

// The book editor's page: its buttons, menus and keys wired to the rest, then the last
// document opened. Each part of the editor is a module of its own beside this one.

// ---------------------------------------------------------------- wiring

for (const button of document.querySelectorAll('[data-block]')) {
	button.addEventListener('click', () => {
		if (button.closest('#style-menu')) applyStyle(button.dataset.block)
		else insert(button.dataset.block)
	})
}

// A dialog doesn't move the page. When one closes the browser gives the focus back to the text,
// and scrolls to the cursor to do it: so the page is put back where it was when the dialog
// opened (unless the dialog opened another document, which has its own page to start at).
{
	const page = document.querySelector('main')
	const showModal = HTMLDialogElement.prototype.showModal
	HTMLDialogElement.prototype.showModal = function () {
		const text = document.querySelector('.ProseMirror'), top = page.scrollTop, left = page.scrollLeft
		this.addEventListener('close', () => {
			if (document.querySelector('.ProseMirror') === text) page.scrollTo(left, top)
		}, { once: true })
		return showModal.call(this)
	}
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
$('uppercase').addEventListener('click', () => changeCase('upper'))
$('lowercase').addEventListener('click', () => changeCase('lower'))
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

$('senders').addEventListener('click', () => viewing ? say('This is an earlier version, only to read.') : openSenders(docId))
$('sender-import-from').addEventListener('change', event => showImportChoices(event.target.value))
$('sender-import-apply').addEventListener('click', applyImport)
$('sender-add').addEventListener('click', () => {
	const count = document.querySelectorAll('#sender-rows .sender-row').length
	const row = senderRow({ name: '', color: NEW_SENDER_COLORS[count % NEW_SENDER_COLORS.length] })
	$('sender-rows').append(row)
	row.children[1].focus()
})
$('senders-cancel').addEventListener('click', () => $('senders-dialog').close(''))
$('senders-save').addEventListener('click', () => {
	saveSenders()
	setDirty(true) // the colors are part of the document: saved with it
	say('Sender colors changed.')
})

$('import').addEventListener('click', () => $('import-file').click())
$('import-file').addEventListener('change', async event => {
	const [file] = event.target.files
	event.target.value = ''
	if (file) await goToImport(file)
})
$('import-report-close').addEventListener('click', () => showImportReport(null))
$('find-replace').addEventListener('click', openFind)
$('check-characters').addEventListener('click', showCharacters)
$('characters-close').addEventListener('click', closeCharacters)

$('save-version').addEventListener('click', showVersionDialog)
$('version-cancel').addEventListener('click', () => $('version-dialog').close())
$('history').addEventListener('click', showHistory)
$('history-close').addEventListener('click', () => $('history-dialog').close())
$('version-back').addEventListener('click', () => goBack(['version', 'compare'], leaveVersion))
$('version-restore').addEventListener('click', restoreVersion)
$('version-compare').addEventListener('click', () => goToComparison(viewing))
$('compare-close').addEventListener('click', () => goBack(['compare', 'as'], closeComparison))
for (const button of document.querySelectorAll('#compare-head [data-as]')) button.addEventListener('click', () => compareAs(button.dataset.as))
$('version-save').addEventListener('click', saveVersion) // (also Enter in the note: the form's own button)
$('print').addEventListener('click', printDocument)
for (const item of document.querySelectorAll('[data-export]')) {
	item.addEventListener('click', () => exportAs(item.dataset.export))
}
$('new').addEventListener('click', goToNew)
$('open').addEventListener('click', () => showOpenDialog(goToDocument))
$('doc-name').addEventListener('focus', event => event.target.select())
$('doc-name').addEventListener('change', commitName)
$('doc-name').addEventListener('input', showStatus) // a new document's tab title follows the name
$('doc-name').addEventListener('keydown', event => {
	if (event.key === 'Enter') {
		event.preventDefault()
		editor?.view.focus() // leaving the field commits the name
	} else if (event.key === 'Escape') {
		event.preventDefault()
		event.target.value = currentName ?? ''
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
	// New, History and Picture, wherever the focus is (Ctrl+Shift+E, J and C, the boxes, are the editor's: styles.js)
	const shifted = event.shiftKey && { KeyN: 'new', KeyH: 'history', KeyP: 'picture' }[event.code]
	if (shifted) {
		event.preventDefault()
		if (shifted === 'picture') insert('figure')
		else $(shifted).click()
		return
	}
	if (event.code === 'KeyH' && !event.shiftKey) {
		event.preventDefault() // (the browser's own history, otherwise: Ctrl+Shift+H is the document's)
		openFind()
	}
	if (event.key.toLowerCase() === 's') {
		event.preventDefault() // (the document saves itself as you go: Ctrl+S keeps a version of it)
		if (!$('version-dialog').open) showVersionDialog()
	}
	if (event.key.toLowerCase() === 'o' && !event.shiftKey) {
		event.preventDefault()
		showOpenDialog(goToDocument)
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
// saved as the page goes out of sight, and as it closes (asking first only if it can't be)
document.addEventListener('visibilitychange', () => {
	if (document.visibilityState === 'hidden') savePageHidden()
})
window.addEventListener('beforeunload', event => {
	if (saveOnClosing()) event.preventDefault()
})

applyZoom(recall('zoom') || 1)
await loadEntryStyles()
// the document the address names (and the version or comparison it names, if any), or else the
// one open last time, or the first
const address = new URLSearchParams(location.search)
const { documents } = await listFiles()
const named = documents.find(doc => doc.id === address.get('doc'))
if (named) {
	await openFile(named)
	await showAddress(address)
} else if (documents.length) {
	const last = recall('lastDocument')
	await openFile(documents.find(doc => doc.id === last) || documents[0])
} else {
	await newFile()
	say('No documents yet. Start writing, and give this one a name (top left) to save it.')
}
window.addEventListener('popstate', () => showAddress())
// for the browser smoke test (tests/browser/smoke.js), and handy in the browser console
window.bookEditor = { get editor() { return editor }, addPicture, importRtf, openFile, getSenders, AUTOSAVE, save, findCharacters, findMatches }
