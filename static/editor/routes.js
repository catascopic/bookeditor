import { api, chapterId, pushUrl } from './common.js'
import { chooseFile, currentName, leaveVersion, listFiles, showVersion, viewing } from './documents.js'
import { closeComparison, showComparison } from './compare.js'

// ---------------------------------------------------------------- where the editor is: the address
//
// An earlier version on show, and a comparison, are places of their own with their own address,
// so that the browser's Back and Forward go between them and the chapter, and a reload comes
// back to the same place:
//
//	?chapter=<ID>                          the chapter, to edit
//	?chapter=<ID>&version=<commit>         an earlier version of it, to read
//	?chapter=<ID>&compare=<from>..<to>     two versions compared ("now": the text as it is now)
//
// (with &version= too, for a comparison opened from a version on show). Whatever puts something
// on show keeps the address up to date (setUrl, in createEditor and the comparison); going
// somewhere new (goTo...) first adds an entry to the browser's history for it.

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
// at: given as it was, since opening the chapter changes it). One at a time, in order.
let showing = Promise.resolve()
export function showAddress(address = new URLSearchParams(location.search)) {
	showing = showing.then(() => show(address), () => show(address))
	return showing
}

async function show(address) {
	const id = address.get('chapter')
	if (id && !(currentName !== null && id === chapterId)) {
		const chapter = (await listFiles()).chapters.find(chapter => chapter.id === id)
		if (!chapter) return
		await chooseFile(chapter) // (which saves the chapter being left, or asks)
		if (currentName === null || chapterId !== id) return
	}
	if (currentName === null) return
	const compare = (address.get('compare') || '').split('..')
	const commits = [address.get('version'), ...compare].filter(commit => commit && commit !== 'now')
	const versions = commits.length ? (await (await api('GET', `/api/versions/${chapterId}`)).json()).versions : []
	const find = commit => (commit === 'now' ? null : versions.find(version => version.id === commit))
	const version = address.get('version') && find(address.get('version'))
	if (version) {
		if (viewing?.id !== version.id) await showVersion(version)
	} else if (viewing) {
		await leaveVersion()
	}
	if (compare.length === 2 && compare.every(commit => commit === 'now' || find(commit))) await showComparison(find(compare[0]), find(compare[1]))
	else closeComparison()
}
