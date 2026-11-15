import { $, api, docId, formatWhen, recall, remember, say, setUrl } from './common.js'
import { noteOf, saveNow } from './documents.js'

// ---------------------------------------------------------------- comparing versions
//
// Two versions of the open document, or a version and the text as it is now, compared word by
// word by the server (see bookdoc/compare.py) and shown in place of the page, as tracked
// changes are: what was put in underlined in green, what was taken out struck through in red.
// Long stretches of unchanged paragraphs are folded away. Compared as text, only the words count;
// compared as HTML (the toggle, Text / HTML), the document as it is saved, formatting and all.

const CONTEXT = 1 // unchanged paragraphs kept in sight either side of a change

const describe = version => version ? `the version of ${formatWhen(version.date)}${noteOf(version, ' (\u201c', '\u201d)')}` : 'the text now'

let shown = null // the comparison on show: { older, newer, as }

// "text" or "html": as the last comparison was made, unless the address says
const lastAs = () => (recall('compareAs') === 'html' ? 'html' : 'text')

// Compare older with newer: each a version ({ id, date, message }), or null for the text now;
// as text or HTML. Whether it could be shown.
export async function showComparison(older, newer = null, as = lastAs()) {
	if (!newer && !(await saveNow())) return false
	as = as === 'html' ? 'html' : 'text'
	let result
	try {
		const query = `from=${older ? older.id : 'now'}&to=${newer ? newer.id : 'now'}&as=${as}`
		result = await (await api('GET', `/api/compare/${docId}?${query}`)).json()
	} catch (error) {
		say(`Could not compare: ${error.message}`, true)
		return false
	}
	$('compare-title').textContent = `From ${describe(older)} to ${describe(newer)}`
	const { changed, added, removed, words_added: plus, words_removed: minus } = result.summary
	$('compare-summary').textContent = changed + added + removed
		? `${plural(changed, as === 'html' ? 'line' : 'paragraph')} changed, ${added} added, ${removed} removed \u00b7 ${plural(plus, 'word')} in, ${minus} out`
		: ''
	for (const button of document.querySelectorAll('#compare-head [data-as]')) {
		button.classList.toggle('active', button.dataset.as === as)
		button.setAttribute('aria-pressed', String(button.dataset.as === as))
	}
	$('compare-page').classList.toggle('as-html', as === 'html')
	$('compare-page').replaceChildren(...rowsShown(result.rows, as))
	shown = { older, newer, as }
	$('compare-view').hidden = false
	document.body.classList.add('comparing')
	$('compare-view').scrollIntoView()
	setUrl({ compare: `${older?.id ?? 'now'}..${newer?.id ?? 'now'}`, as: as === 'html' ? 'html' : null })
	return true
}

// The toggle: the same two compared the other way (a way of looking, not a place: no history entry).
export async function compareAs(as) {
	if (!shown || shown.as === as) return
	remember('compareAs', as)
	await showComparison(shown.older, shown.newer, as)
}

export function closeComparison() {
	$('compare-view').hidden = true
	document.body.classList.remove('comparing')
	shown = null
	setUrl({ compare: null, as: null })
}

const plural = (count, word) => `${count} ${word}${count === 1 ? '' : 's'}`

function rowElement(row) {
	const element = Object.assign(document.createElement('p'), { className: `row ${row.kind}` })
	if (row.label) element.append(Object.assign(document.createElement('span'), { className: 'row-label', textContent: row.label }))
	for (const part of row.parts) {
		element.append(part.op === 'same' ? part.text : Object.assign(document.createElement(part.op), { textContent: part.text }))
	}
	return element
}

// The rows, with each long run of unchanged ones folded into a button that unfolds it.
function rowsShown(rows, as) {
	if (!rows.some(row => row.kind !== 'same')) {
		const same = as === 'html' ? 'No differences: the HTML is the same.' : 'No differences: the words are the same.'
		return [Object.assign(document.createElement('p'), { className: 'nothing', textContent: same })]
	}
	const near = rows.map((row, i) => rows.slice(Math.max(0, i - CONTEXT), i + CONTEXT + 1).some(other => other.kind !== 'same'))
	const shown = []
	for (let i = 0; i < rows.length;) {
		if (near[i]) {
			shown.push(rowElement(rows[i++]))
			continue
		}
		const start = i
		while (i < rows.length && !near[i]) i++
		const folded = rows.slice(start, i)
		const unfold = Object.assign(document.createElement('button'), {
			type: 'button', className: 'unchanged', textContent: `${plural(folded.length, as === 'html' ? 'line' : 'paragraph')} unchanged`,
		})
		unfold.addEventListener('click', () => unfold.replaceWith(...folded.map(rowElement)))
		shown.push(unfold)
	}
	return shown
}
