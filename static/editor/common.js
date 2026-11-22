// What every part of the editor shares: the editor itself, and small helpers for the page
// and the server.

export const $ = id => document.getElementById(id)

// The editor for the open document: a fresh one per document (see createEditor in
// documents.js, the only place it changes). Every module that imports it sees the current one.
export let editor = null

export function setEditor(value) {
	editor = value
}

// The open document's ID (see bookdoc/documents.py). A new document is given one straight away, so
// pictures added to it have a folder to go in before it is saved.
export let docId = null

export function setDocId(value) {
	docId = value
}

// Where the editor shows a picture from: a document's file calls its pictures "images/<file>",
// meaning its own folder's.
// An earlier version on show (see history.js) has its pictures as they were in it.
export let pictureVersion = null

export function setPictureVersion(value) {
	pictureVersion = value
}

export const pictureUrl = src => (!docId || !/^images\//.test(src) ? src
	: pictureVersion ? `/doc/${docId}/version/${pictureVersion}/${src}` : `/doc/${docId}/${src}`)

// When a version was saved, as people read it: "Nov 13, 2026, 3:42 PM".
export const formatWhen = iso => new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })

// The same, for a column of them: every one as wide, with leading zeros. { date: "2026-11-05", time: "09:04 PM" }
export function stamp(iso) {
	const when = new Date(iso)
	const two = number => String(number).padStart(2, '0')
	return {
		date: `${when.getFullYear()}-${two(when.getMonth() + 1)}-${two(when.getDate())}`,
		time: `${two(when.getHours() % 12 || 12)}:${two(when.getMinutes())} ${when.getHours() < 12 ? 'AM' : 'PM'}`,
	}
}

// Where a new block (a box, a picture) goes: in place of the empty paragraph the cursor is in,
// or else below the block the cursor is in. The range it takes: { from, to }, empty to insert.
export function newBlockRange(selection) {
	const { $from } = selection
	const top = $from.depth > 0 ? $from.node(1) : null
	if (top?.type.name === 'paragraph' && !top.content.size) return { from: $from.before(1), to: $from.after(1) }
	const at = top ? $from.after(1) : selection.to
	return { from: at, to: at }
}

// The panel beside the page shows while any of its sections (find and replace, the import's
// problems, characters to check) has something in it.
export function updatePanel() {
	$('problems').hidden = [...$('problems').querySelectorAll(':scope > section')].every(section => section.hidden)
}

// A message in the status bar.
export function say(message, isError = false) {
	$('status-message').textContent = message
	$('status-message').classList.toggle('error', isError)
}

// The response to a request; or an error with the response's status (error.status) and a
// message saying why, if the server did (as JSON: { error }), or else the status.
export async function api(method, url, body) {
	const response = await fetch(url, { method, body })
	if (!response.ok) {
		const why = await response.json().then(data => data.error, () => null)
		throw Object.assign(new Error(why || `${response.status} ${response.statusText}`), { status: response.status })
	}
	return response
}

// The page's address says where the editor is (see routes.js). setUrl changes it in place, for
// the place the editor is now (a value of null takes that part out); pushUrl first makes a new
// entry in the browser's history, for going somewhere new, so that Back comes back here.
export function setUrl(changes) {
	const url = new URL(location.href)
	for (const [key, value] of Object.entries(changes)) {
		if (value == null) url.searchParams.delete(key)
		else url.searchParams.set(key, value)
	}
	if (url.href !== location.href) history.replaceState(history.state, '', url)
}

export function pushUrl() {
	history.pushState({ from: location.search }, '', location.href)
}

// localStorage is only a convenience; the app works without it
export function remember(key, value) {
	try { localStorage.setItem(key, value) } catch {}
}
export function recall(key) {
	try { return localStorage.getItem(key) } catch { return null }
}
