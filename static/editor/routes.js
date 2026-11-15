import { $, api, docId, pushUrl, setUrl } from './common.js'
import { chooseFile, currentName, importRtf, leaveVersion, listFiles, newFile, readyToLeave, showVersion, viewing } from './documents.js'
import { closeComparison, showComparison } from './compare.js'

// ---------------------------------------------------------------- where the editor is: the address
//
// Each document, an earlier version of one, and a comparison are places of their own with their
// own address, so that the browser's Back and Forward go between them, and a reload comes back
// to the same place:
//
//	(no doc)                           a new document, not yet named and saved
//	?doc=<ID>                          the document, to edit
//	?doc=<ID>&version=<commit>         an earlier version of it, to read
//	?doc=<ID>&compare=<from>..<to>     two versions compared ("now": the text as it is now),
//	                                   as text, or with &as=html, as HTML
//
// (with &version= too, for a comparison opened from a version on show). Whatever puts something
// on show keeps the address up to date (setUrl, in createEditor and the comparison); going
// somewhere new (goTo...) first adds an entry to the browser's history for it.
//
// These are the browser's history entries like any others (history.pushState): only the page
// isn't loaded again for each one. What it shows is put right instead (showAddress).

// (The document being left is saved, or let go, first: only then is there somewhere to go. The
// browser can't take an entry out of its history, so one is only made for a move that happens.)
export async function goToDocument(doc) {
	if (currentName !== null && doc.id === docId) return chooseFile(doc) // (it is open: nowhere to go)
	$('open-dialog').close()
	if (!(await readyToLeave())) return
	pushUrl()
	if (!(await chooseFile(doc, true))) history.back()
}

export async function goToNew() {
	if (!(await readyToLeave())) return
	pushUrl()
	if (!(await newFile(true))) history.back()
}

export async function goToImport(file) {
	if (!(await readyToLeave())) return
	pushUrl()
	if (!(await importRtf(file, true))) history.back() // (it couldn't be read)
}

export async function goToVersion(version) {
	pushUrl()
	if (!(await showVersion(version))) history.back()
}

export async function goToComparison(older, newer = null) {
	pushUrl()
	if (!(await showComparison(older, newer))) history.back()
}

// Leave a version or a comparison (taking those parts out of the address): as the browser's
// Back would, when that is where it goes back to, or else by doing otherwise. (Back may go
// elsewhere: to a comparison a version was opened from, or nowhere, for a page opened there.)
export function goBack(parts, otherwise) {
	const target = new URLSearchParams(location.search)
	parts.forEach(part => target.delete(part))
	if (history.state?.from !== undefined && new URLSearchParams(history.state.from).toString() === target.toString()) history.back()
	else otherwise()
}

// Show the place the address names (after Back or Forward, or the address the page was opened
// at: given as it was, since opening the document changes it). One at a time, in order.
let showing = Promise.resolve()
export function showAddress(address = new URLSearchParams(location.search)) {
	showing = showing.then(() => show(address), () => show(address))
	return showing
}

// Asked to leave a new document with unsaved changes, and told not to: the address says where
// the editor still is.
const stayed = () => setUrl({ doc: currentName !== null ? docId : null, version: null, compare: null, as: null })

async function show(address) {
	const id = address.get('doc')
	if (!id) {
		// a new document: it was never saved, so going back to it starts another (what it held is gone)
		if (currentName !== null && !(await newFile())) stayed()
		return
	}
	if (!(currentName !== null && id === docId)) {
		const doc = (await listFiles()).documents.find(doc => doc.id === id)
		if (!doc) return
		if (!(await chooseFile(doc))) return stayed() // (it saves the document being left, or asks)
	}
	if (currentName === null) return
	const compare = (address.get('compare') || '').split('..')
	const commits = [address.get('version'), ...compare].filter(commit => commit && commit !== 'now')
	const versions = commits.length ? (await (await api('GET', `/api/versions/${docId}`)).json()).versions : []
	const find = commit => (commit === 'now' ? null : versions.find(version => version.id === commit))
	const version = address.get('version') && find(address.get('version'))
	if (version) {
		if (viewing?.id !== version.id) await showVersion(version)
	} else if (viewing) {
		await leaveVersion()
	}
	if (compare.length === 2 && compare.every(commit => commit === 'now' || find(commit))) {
		await showComparison(find(compare[0]), find(compare[1]), address.get('as') || 'text')
	} else {
		closeComparison()
	}
}
