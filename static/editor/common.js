// What every part of the editor shares: the editor itself, and small helpers for the page
// and the server.

export const $ = id => document.getElementById(id)

// The editor for the open document: a fresh one per document (see createEditor in
// documents.js, the only place it changes). Every module that imports it sees the current one.
export let editor = null

export function setEditor(value) {
	editor = value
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

// A message in the status bar.
export function say(message, isError = false) {
	$('status-message').textContent = message
	$('status-message').classList.toggle('error', isError)
}

// The response to a request, or an error starting with its status ("409 …"), saying why if
// the server did (as JSON: { error })
export async function api(method, url, body) {
	const response = await fetch(url, { method, body })
	if (!response.ok) {
		const why = await response.json().then(data => data.error, () => null)
		throw new Error(`${response.status} ${why || response.statusText}`)
	}
	return response
}

// localStorage is only a convenience; the app works without it
export function remember(key, value) {
	try { localStorage.setItem(key, value) } catch {}
}
export function recall(key) {
	try { return localStorage.getItem(key) } catch { return null }
}
