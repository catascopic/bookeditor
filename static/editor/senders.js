import { Extension } from '@tiptap/core'
import { Plugin } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { $, api, editor, say } from './common.js'

// ---------------------------------------------------------------- message sender colors
//
// The senders and their colors are a table in the document itself (see the top of
// bookdoc/format.py), so a document looks the same wherever it is opened and in any past
// version. A message is colored by looking its From line up in that table. To keep the
// colors the same from one document to the next, a document can import another's table.

let senders = [] // the open document's table: [{ name, color }]

export const getSenders = () => senders
export const setSenders = list => { senders = list }

const senderKey = name => name.trim().split(/\s+/).join(' ').toLowerCase()

// The table travels with the document's blocks as a <script> ahead of them (the same text the
// server reads and writes): this takes it off a document as loaded, and puts it on for a save.
const TABLE_SCRIPT = /<script\b[^>]*\bid="senders"[^>]*>([\s\S]*?)<\/script>\n?/

export function splitSenders(text) {
	const match = TABLE_SCRIPT.exec(text)
	if (!match) return { senders: [], html: text }
	let list = []
	try { list = JSON.parse(match[1]) } catch { /* an unreadable table is an empty one */ }
	return { senders: Array.isArray(list) ? list : [], html: text.replace(TABLE_SCRIPT, '') }
}

export const withSenders = html =>
	`<script type="application/json" id="senders">${JSON.stringify(senders).replace(/</g, '\\u003c')}</script>\n${html}`

// White or black, whichever reads better on the color (same rule as bookdoc.text_color_on).
function textColorOn(color) {
	const [r, g, b] = [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16) / 255)
	return 0.299 * r + 0.587 * g + 0.114 * b > 0.6 ? '#000000' : '#ffffff'
}

export const SenderColors = Extension.create({
	name: 'senderColors',
	addProseMirrorPlugins() {
		return [new Plugin({
			props: {
				decorations(state) {
					const colors = new Map(senders.map(sender => [senderKey(sender.name), sender.color]))
					const decorations = []
					state.doc.forEach((node, pos) => {
						if (node.type.name !== 'message') return
						const color = colors.get(senderKey(node.firstChild.textContent))
						if (!color) return
						decorations.push(Decoration.node(pos, pos + node.nodeSize, {
							style: `--sender: ${color}; --sender-text: ${textColorOn(color)}`,
						}))
					})
					return DecorationSet.create(state.doc, decorations)
				},
			},
		})]
	},
})

// The Senders dialog: one row per sender, with a color and the name as written in From.
export function senderRow(sender) {
	const row = document.createElement('div')
	row.className = 'sender-row'
	const color = Object.assign(document.createElement('input'), { type: 'color', value: sender.color, title: 'Color' })
	const name = Object.assign(document.createElement('input'), {
		type: 'text', value: sender.name, placeholder: 'Name, as written after From:', spellcheck: false,
	})
	const preview = Object.assign(document.createElement('span'), { className: 'sender-preview' })
	const paint = () => {
		preview.textContent = `From: ${name.value || '…'}`
		preview.style.background = color.value
		preview.style.color = textColorOn(color.value)
	}
	color.addEventListener('input', paint)
	name.addEventListener('input', paint)
	paint()
	const remove = Object.assign(document.createElement('button'), { type: 'button', textContent: 'Remove' })
	remove.addEventListener('click', () => row.remove())
	row.append(color, name, preview, remove)
	return row
}

// Names used in From lines of the open document that have no color yet: offered as rows to fill in.
function unlistedSenders() {
	const known = new Set(senders.map(sender => senderKey(sender.name)))
	const names = []
	editor.state.doc.forEach(node => {
		if (node.type.name !== 'message') return
		const name = node.firstChild.textContent.trim()
		if (name && !known.has(senderKey(name))) {
			known.add(senderKey(name))
			names.push(name)
		}
	})
	return names
}

export const NEW_SENDER_COLORS = ['#b3261e', '#1a5fb4', '#26734d', '#8e44ad', '#b25e00', '#0e7c86', '#a3195b', '#5c6b1e']

export function openSenders(current) {
	const rows = $('sender-rows')
	const fresh = unlistedSenders().map((name, i) => ({
		name, color: NEW_SENDER_COLORS[(senders.length + i) % NEW_SENDER_COLORS.length],
	}))
	rows.replaceChildren(...[...senders, ...fresh].map(senderRow))
	$('sender-import-rows').replaceChildren()
	$('sender-import-apply').hidden = true
	fillImportChoices(current)
	$('senders-dialog').showModal()
}

// What the dialog shows is applied to the open document: it counts as a change to be saved.
export function saveSenders() {
	senders = [...document.querySelectorAll('#sender-rows .sender-row')]
		.map(row => ({ color: row.children[0].value, name: row.children[1].value.trim() }))
		.filter(sender => sender.name)
	editor.view.dispatch(editor.state.tr) // redraw the messages in their new colors
}

// ---- importing the colors of another document

const dialogRows = () => [...document.querySelectorAll('#sender-rows .sender-row')]

// the other documents of the folder, to choose from
async function fillImportChoices(current) {
	const choose = $('sender-import-from')
	choose.replaceChildren(new Option('Import colors from another document…', ''))
	try {
		const { documents } = await (await api('GET', '/api/files')).json()
		for (const doc of documents) if (doc.id !== current) choose.append(new Option(doc.name, doc.id))
	} catch { /* no list: the choice stays empty */ }
}

// Each sender of the chosen document beside what the dialog has now: new ones are ticked to be
// added; ones whose color differs are left unticked, to replace the color here only if asked.
export async function showImportChoices(id) {
	const box = $('sender-import-rows')
	box.replaceChildren()
	$('sender-import-apply').hidden = true
	if (!id) return
	let theirs
	try {
		theirs = (await (await api('GET', `/api/doc/${id}/senders`)).json()).senders
	} catch (error) {
		const name = $('sender-import-from').selectedOptions[0]?.textContent
		return say(`Could not read the colors of ${name}: ${error.message}`, true)
	}
	const here = new Map(dialogRows().map(row => [senderKey(row.children[1].value), row.children[0].value]))
	let offered = 0
	for (const sender of theirs) {
		const mine = here.get(senderKey(sender.name))
		if (mine === sender.color) continue // already the same
		const line = document.createElement('label')
		line.className = 'sender-import-row'
		const tick = Object.assign(document.createElement('input'), { type: 'checkbox', checked: mine === undefined })
		tick.dataset.name = sender.name
		tick.dataset.color = sender.color
		const swatch = Object.assign(document.createElement('span'), {
			className: 'sender-preview', textContent: `From: ${sender.name}`,
		})
		swatch.style.background = sender.color
		swatch.style.color = textColorOn(sender.color)
		const note = Object.assign(document.createElement('span'), {
			className: 'sender-import-note', textContent: mine === undefined ? 'new here' : `here ${mine}: replace`,
		})
		line.append(tick, swatch, note)
		box.append(line)
		offered++
	}
	if (!offered) box.textContent = theirs.length ? 'This document already has all of these colors.' : 'That document has no sender colors.'
	$('sender-import-apply').hidden = !offered
}

// Add the ticked senders to the dialog's rows (still to be saved with the dialog's Save).
export function applyImport() {
	for (const tick of document.querySelectorAll('#sender-import-rows input:checked')) {
		const { name, color } = tick.dataset
		const row = dialogRows().find(row => senderKey(row.children[1].value) === senderKey(name))
		if (row) {
			row.children[0].value = color
			row.children[0].dispatchEvent(new Event('input'))
		} else {
			$('sender-rows').append(senderRow({ name, color }))
		}
	}
	$('sender-import-rows').replaceChildren()
	$('sender-import-apply').hidden = true
	$('sender-import-from').value = ''
}
