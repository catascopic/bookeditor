import { $, api, chapterId, formatWhen, say } from './common.js'
import { currentName, noteOf, showVersion } from './documents.js'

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
		const item = document.createElement('li')
		item.append(button)
		return item
	}))
	if (!versions.length) {
		$('history-list').append(Object.assign(document.createElement('li'), {
			className: 'empty', textContent: 'No versions yet. Save one with Ctrl+S (File, Save version).',
		}))
	}
	$('history-dialog').showModal()
}
