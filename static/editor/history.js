import { $, api, chapterId, formatWhen, say } from './common.js'
import { currentName, noteOf, showVersion } from './documents.js'
import { showComparison } from './compare.js'

// ---------------------------------------------------------------- history
//
// History (File menu): the versions of the open chapter saved with Save version (Ctrl+S),
// newest first (see bookdoc/versions.py). Choosing one shows it in the editor, only to read,
// with a banner to restore it or go back to the current text (showVersion in documents.js).

export async function showHistory() {
	if (currentName === null) return say('This document has no versions yet: give it a name, then save one (Ctrl+S).')
	let versions
	try {
		versions = (await (await api('GET', `/api/versions/${chapterId}`)).json()).versions
	} catch (error) {
		return say(`Could not read the history: ${error.message}`, true)
	}
	$('history-name').textContent = currentName
	$('history-list').replaceChildren(...versions.map(version => {
		const button = Object.assign(document.createElement('button'), { type: 'button' })
		button.append(
			Object.assign(document.createElement('span'), { className: 'when', textContent: formatWhen(version.date) }),
			Object.assign(document.createElement('span'), { className: 'note', textContent: noteOf(version) }))
		button.addEventListener('click', () => {
			$('history-dialog').close()
			showVersion(version)
		})
		// ticked to compare: one (with the text now) or two (with each other)
		const tick = Object.assign(document.createElement('input'), { type: 'checkbox', title: 'Compare' })
		tick.addEventListener('change', () => {
			if (tick.checked) ticked.push(version)
			else ticked.splice(ticked.indexOf(version), 1)
			if (ticked.length > 2) [...$('history-list').querySelectorAll('input')][versions.indexOf(ticked.shift())].checked = false
			showCompareButton()
		})
		const item = document.createElement('li')
		item.append(tick, button)
		return item
	}))
	const ticked = []
	const showCompareButton = () => {
		$('history-compare').disabled = !ticked.length
		$('history-compare').textContent = ticked.length === 2 ? 'Compare these two' : ticked.length ? 'Compare with the text now' : 'Compare'
	}
	showCompareButton()
	$('history-compare').onclick = () => {
		const [older, newer] = [...ticked].sort((a, b) => versions.indexOf(b) - versions.indexOf(a)) // (the list is newest first)
		$('history-dialog').close()
		showComparison(older, newer ?? null)
	}
	if (!versions.length) {
		$('history-list').append(Object.assign(document.createElement('li'), {
			className: 'empty', textContent: 'No versions yet. Save one with Ctrl+S (File, Save version).',
		}))
	}
	$('history-dialog').showModal()
}
