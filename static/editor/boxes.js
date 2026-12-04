import { Extension, Node, mergeAttributes } from '@tiptap/core'
import { CodeBlock } from '@tiptap/extension-code-block'
import { Plugin, PluginKey, Selection, TextSelection } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { $, api, editor, newBlockRange, say } from './common.js'
import { inFootnote } from './footnotes.js'

// Messages, journal and casebook entries, suspect lists and code blocks: boxes in the text (see
// "boxes" below), and the Insert menu, which adds them, pictures and dinkuses (see INSERTS, at
// the end).

// A code block is TipTap's, which holds only text; this one holds footnote markers too.
export const Code = CodeBlock.extend({ content: '(text | footnoteRef)*' })

// ---------------------------------------------------------------- lines
//
// The lines at the top of a box: a message's From and To, a suspect's name. Each is one line of
// plain text; Enter or Tab moves to the next part of the box. (also: the class it had before)
export function boxLine(name, cssClass, also) {
	return Node.create({
		name,
		content: 'text*',
		marks: '',
		defining: true,
		isolating: true,
		parseHTML: () => [{ tag: `div.${cssClass}` }, ...also ? [{ tag: `div.${also}` }] : []],
		renderHTML: () => ['div', { class: cssClass }, 0],
		addKeyboardShortcuts() {
			const next = () => {
				const { $from } = this.editor.state.selection
				if ($from.parent.type.name !== name) return false
				return this.editor.commands.setTextSelection($from.after() + 1)
			}
			// Left and right arrows past the end of a line go to the start of the next part.
			// (Up and down are left to the browser: From and To are on one line, so they move
			// to the line above or below the band.)
			const forward = () => {
				const { selection } = this.editor.state
				const { $from } = selection
				if (!selection.empty || $from.parent.type.name !== name) return false
				if ($from.parentOffset < $from.parent.content.size) return false
				return this.editor.commands.setTextSelection($from.after() + 1)
			}
			const back = () => {
				const { selection } = this.editor.state
				const { $from } = selection
				if (!selection.empty || $from.parent.type.name !== name || $from.parentOffset > 0) return false
				if ($from.index($from.depth - 1) === 0) return false // the top of the box: leave it as it is
				return this.editor.commands.setTextSelection($from.before() - 1)
			}
			return {
				Enter: next,
				Tab: next,
				ArrowRight: forward,
				ArrowLeft: back,
			}
		},
	})
}

export const BOX_LINES = [
	boxLine('messageFrom', 'message-from', 'email-from'),
	boxLine('messageTo', 'message-to', 'email-to'),
	boxLine('suspectName', 'suspect-name'),
]

// ---------------------------------------------------------------- the boxes

// A journal entry: paragraphs, with headers and subheaders (the Style menu's Header and
// Subheader) anywhere among them. Its style names a style in styles.json that is like a journal
// entry's (casebook, for one); with none, it is a journal entry's own.
export const Journal = Node.create({
	name: 'journal',
	group: 'block',
	content: '(paragraph | heading)+',
	defining: true,
	addAttributes: () => ({
		style: {
			default: null,
			parseHTML: element => element.dataset.style || (element.classList.contains('casebook') ? 'casebook' : null),
			renderHTML: attributes => attributes.style ? { 'data-style': attributes.style } : {},
		},
	}),
	parseHTML: () => [{ tag: 'div.journal' }, { tag: 'div.casebook' }],
	renderHTML: ({ HTMLAttributes }) => ['div', mergeAttributes({ class: 'journal' }, HTMLAttributes), 0],
})

// A message: From, To, then its text.
export const Message = Node.create({
	name: 'message',
	group: 'block',
	content: 'messageFrom messageTo paragraph+',
	defining: true,
	parseHTML: () => [{ tag: 'div.message' }, { tag: 'div.email' }],
	renderHTML: () => ['div', { class: 'message' }, 0],
	addKeyboardShortcuts() {
		return {
			// Backspace at the very start of From, To or the first body paragraph would otherwise
			// try to merge the pieces of the message together, so it does nothing there. The one
			// exception: when the body is empty, Backspace at its start deletes the whole message,
			// as it does for a journal entry or code block. From and To don't count as body.
			Backspace: () => {
				const { selection } = this.editor.state
				const { $from } = selection
				if (!selection.empty || $from.parentOffset > 0 || $from.depth < 2) return false
				const message = $from.node($from.depth - 1)
				if (message.type.name !== 'message' || $from.index($from.depth - 1) > 2) return false
				let bodyEmpty = true
				message.forEach((child, _offset, index) => { if (index >= 2 && child.textContent !== '') bodyEmpty = false })
				if (bodyEmpty && $from.index($from.depth - 1) === 2) {
					const pos = $from.before($from.depth - 1)
					return this.editor.commands.command(({ tr }) => {
						tr.replaceWith(pos, pos + message.nodeSize, this.editor.schema.nodes.paragraph.create())
						tr.setSelection(TextSelection.create(tr.doc, pos + 1))
						return true
					})
				}
				return true
			},
		}
	},
})

// A suspect list: suspects, each a name, a level (1 to 5, shown as so many stars, which are
// clicked to change it: see BoxDecorations), and paragraphs about them.
export const LEVELS = [1, 2, 3, 4, 5]
const levelOf = value => LEVELS.includes(Number(value)) ? Number(value) : 1

export const SuspectList = Node.create({
	name: 'suspectList',
	group: 'block',
	content: 'suspect+',
	defining: true,
	parseHTML: () => [{ tag: 'div.suspects' }],
	renderHTML: () => ['div', { class: 'suspects' }, 0],
})

export const Suspect = Node.create({
	name: 'suspect',
	content: 'suspectName paragraph+',
	defining: true,
	addAttributes: () => ({
		level: {
			default: 1,
			parseHTML: element => levelOf(element.dataset.level),
			renderHTML: attributes => ({ 'data-level': levelOf(attributes.level) }),
		},
	}),
	parseHTML: () => [{ tag: 'div.suspect' }],
	renderHTML: ({ HTMLAttributes }) => ['div', mergeAttributes({ class: 'suspect' }, HTMLAttributes), 0],
})

const newSuspect = (schema, paras = [schema.nodes.paragraph.create()]) =>
	schema.nodes.suspect.create({ level: 1 }, [schema.nodes.suspectName.create(), ...paras])

// What is drawn over the boxes but isn't in them: each suspect's name is followed by its stars.
const boxDecorationsKey = new PluginKey('boxDecorations')

function boxDecorations(state) {
	const decorations = []
	state.doc.forEach((top, start) => {
		if (top.type.name === 'suspectList') {
			top.forEach((suspect, offset) => {
				const name = suspect.firstChild
				const end = start + 1 + offset + 1 + name.nodeSize - 1 // the end of the name's text
				const { level } = suspect.attrs
				const empty = !name.content.size
				decorations.push(Decoration.widget(end, (view, getPos) => starsWidget(view, getPos, level, empty), {
					side: 1, key: `stars-${level}-${empty}`, ignoreSelection: true, stopEvent: () => true,
				}))
			})
		}
	})
	return DecorationSet.create(state.doc, decorations)
}

// A suspect's stars, all five: as many filled as its level, the rest faint. A click on one
// makes that the level. (Before them, while the name is empty, its prompt.)
function starsWidget(view, getPos, level, empty) {
	const widget = document.createElement('span')
	widget.className = 'suspect-stars'
	widget.contentEditable = 'false'
	if (empty) {
		const prompt = document.createElement('span')
		prompt.className = 'suspect-prompt'
		prompt.textContent = 'Name'
		widget.append(prompt)
	}
	for (const n of LEVELS) {
		const star = document.createElement('span')
		star.className = n <= level ? 'star on' : 'star'
		star.textContent = '★'
		star.title = `Level ${n} of 5`
		star.dataset.level = n
		widget.append(star)
	}
	widget.addEventListener('mousedown', event => {
		event.preventDefault() // (the cursor stays where it is)
		const n = Number(event.target.dataset?.level)
		if (!n || !view.editable) return
		// the suspect the stars belong to: they are at the end of its name
		const at = getPos()
		if (at === undefined) return
		const $at = view.state.doc.resolve(at)
		if ($at.depth < 3 || $at.node(2).type.name !== 'suspect') return
		if ($at.node(2).attrs.level !== n) view.dispatch(view.state.tr.setNodeAttribute($at.before(2), 'level', n))
	})
	return widget
}

export const BoxDecorations = Extension.create({
	name: 'boxDecorations',
	addProseMirrorPlugins: () => [new Plugin({
		key: boxDecorationsKey,
		state: {
			init: (config, state) => boxDecorations(state),
			apply: (tr, decorations, old, state) => tr.docChanged ? boxDecorations(state) : decorations,
		},
		props: { decorations: state => boxDecorationsKey.getState(state) },
	})],
})

// ---------------------------------------------------------------- boxes
//
// Messages, journal and casebook entries, suspect lists and code blocks are boxes: inserted,
// filled and deleted, but never turned into one another or into paragraphs (cut and paste
// moves text between them). Body, chapter and section are the only styles, and only paragraphs
// and headers in the text or in a journal entry take them (there, chapter and section are its
// headers and subheaders).
//
// Inserting a box with body paragraphs selected puts them inside it, which is how paragraphs
// the RTF importer couldn't place get fixed. Otherwise a new, empty box goes below the block
// the cursor is in, or in place of an empty paragraph. A suspect list asked for in a suspect
// list adds a suspect, below the one the cursor is in.

const BOX_NAMES = {
	message: 'a message', journal: 'a journal entry', casebook: 'a casebook entry', suspects: 'a suspect list', code: 'a code block',
}
// what text can't run into or out of: the boxes, and pictures and the footnotes too
const BOXES = new Set(['message', 'journal', 'suspectList', 'codeBlock', 'figure', 'figureRow', 'footnotes'])

export function insertBox(kind) {
	if (!editor) return false
	if (inFootnote()) return say('A footnote holds only text.'), false
	const { state } = editor
	const { $from, $to, empty } = state.selection
	const { schema } = state
	const { message, messageFrom, messageTo, journal, suspectList, codeBlock, paragraph } = schema.nodes
	if (kind === 'suspects' && empty && $from.depth >= 2 && $from.node(1).type === suspectList) {
		const after = $from.after(2)
		return editor.chain().focus().command(({ tr }) => {
			tr.insert(after, newSuspect(schema))
			tr.setSelection(TextSelection.create(tr.doc, after + 2)) // in its name
			tr.scrollIntoView()
			return true
		}).run()
	}
	let paras, from, to
	if (!empty) {
		const range = $from.blockRange($to)
		const picked = []
		if (range && range.depth === 0) for (let i = range.startIndex; i < range.endIndex; i++) picked.push(range.parent.child(i))
		if (!picked.length || picked.some(node => node.type !== paragraph))
			return say(`To put text in ${BOX_NAMES[kind]}, select body paragraphs only. For a new one, click where it should go.`), false
		paras = picked.map(p => paragraph.create({ ...p.attrs, note: null }, p.content)) // which answers any import note
		;({ start: from, end: to } = range)
	} else {
		;({ from, to } = newBlockRange(state.selection))
		paras = [paragraph.create()]
	}
	const box = kind === 'message' ? message.create(null, [messageFrom.create(), messageTo.create(), ...paras])
		: kind === 'journal' ? journal.create(null, paras)
		: kind === 'casebook' ? journal.create({ style: 'casebook' }, paras)
		: kind === 'suspects' ? suspectList.create(null, [newSuspect(schema, paras)])
		: codeBlock.create(null, codeContent(paras))
	// the cursor goes in From, the entry's first line, the suspect's name or the code
	const into = { message: 2, casebook: 2, journal: 2, suspects: 3, code: 1 }[kind]
	return editor.chain().focus().command(({ tr }) => {
		tr.replaceWith(from, to, box)
		tr.setSelection(TextSelection.create(tr.doc, from + into))
		tr.scrollIntoView()
		return true
	}).run()
}

// The paragraphs' text, a line each, as the content of a code block: no formatting, but
// footnote markers stay.
function codeContent(paras) {
	const { schema } = editor.state
	const out = []
	paras.forEach((para, index) => {
		if (index) out.push(schema.text('\n'))
		para.forEach(child => {
			if (child.isText) out.push(schema.text(child.text))
			else if (child.type.name === 'footnoteRef') out.push(child)
		})
	})
	return out
}

// whether a box (or a part of one) has nothing in it: no text, no footnote marker
function blank(node) {
	let found = false
	node.descendants(child => {
		if (child.isInline) found = true
		return !found
	})
	return !found
}

// The edges of a box are firm: Backspace and Delete never merge its text with the text
// outside, nor pull a paragraph out of it. Next to a box, an empty paragraph goes, and any
// other Backspace steps into the box. A box itself goes once it is empty.
export const BoxEdges = Extension.create({
	name: 'boxEdges',
	priority: 1000,
	addKeyboardShortcuts() {
		const editor = this.editor
		const isText = node => node.type.name === 'paragraph' || node.type.name === 'heading'
		// (the cursor to the end of the line before pos)
		const backTo = pos => editor.commands.command(({ tr }) => {
			tr.setSelection(Selection.near(tr.doc.resolve(pos), -1))
			return true
		})
		// a box replaced by an empty paragraph
		const unbox = (start, box) => editor.commands.command(({ tr }) => {
			tr.replaceWith(start, start + box.nodeSize, editor.schema.nodes.paragraph.create())
			tr.setSelection(TextSelection.create(tr.doc, start + 1))
			return true
		})
		// A suspect taken out of its list: the cursor goes to the end of the one before (or the
		// start of the one after). The list's last suspect takes the list with it.
		const dropSuspect = ($from, list, start) => {
			if (list.childCount === 1) return unbox(start, list)
			const at = $from.before(2), suspect = $from.node(2)
			return editor.commands.command(({ tr }) => {
				tr.delete(at, at + suspect.nodeSize)
				tr.setSelection(Selection.near(tr.doc.resolve(at), $from.index(1) > 0 ? -1 : 1))
				return true
			})
		}
		return {
			Backspace: () => {
				const { selection, doc } = editor.state
				const { $from } = selection
				if (!selection.empty || $from.depth === 0 || $from.parentOffset > 0) return false
				const top = $from.node(1), start = $from.before(1)
				if ($from.depth === 1 && isText(top)) {
					const index = $from.index(0)
					const before = index > 0 ? doc.child(index - 1) : null
					if (!before || !BOXES.has(before.type.name)) return false
					return editor.commands.command(({ tr }) => {
						if (top.type.name === 'paragraph' && !top.content.size) tr.delete(start, start + top.nodeSize)
						tr.setSelection(Selection.near(tr.doc.resolve(start), -1))
						return true
					})
				}
				// An entry, at the start of its first line: it goes if it is empty, and an empty first
				// line goes if there are more. (Later lines join the one before, as anywhere.)
				if (top.type.name === 'journal' && $from.depth === 2 && $from.index(1) === 0) {
					if (blank(top)) return unbox(start, top)
					const line = $from.before(2)
					if (!$from.parent.content.size && top.childCount > 1) return editor.commands.command(({ tr }) => {
						tr.delete(line, line + $from.parent.nodeSize)
						tr.setSelection(TextSelection.create(tr.doc, line + 1))
						return true
					})
					return true
				}
				// A suspect: at the start of its name or its first paragraph. An empty suspect goes;
				// an empty first paragraph goes if there are more; otherwise back a line. (Later
				// paragraphs join the one before, as anywhere.)
				if (top.type.name === 'suspectList' && $from.depth === 3 && $from.index(2) <= 1) {
					const suspect = $from.node(2), index = $from.index(2), line = $from.before(3)
					if (blank(suspect)) return dropSuspect($from, top, start)
					if (index === 1 && !$from.parent.content.size && suspect.childCount > 2) return editor.commands.command(({ tr }) => {
						tr.delete(line, line + $from.parent.nodeSize)
						tr.setSelection(TextSelection.create(tr.doc, line + 1))
						return true
					})
					if (index === 0 && $from.index(1) === 0) return true // the top of the list
					return backTo(line)
				}
				// an empty code block TipTap turns back into an empty paragraph; a full one stays
				if (top.type.name === 'codeBlock') return top.content.size > 0
				return false
			},
			Delete: () => {
				const { selection, doc } = editor.state
				const { $from } = selection
				if (!selection.empty || $from.depth === 0 || $from.parentOffset < $from.parent.content.size) return false
				const top = $from.node(1), start = $from.before(1)
				if ($from.depth === 1 && isText(top)) {
					const after = doc.maybeChild($from.index(0) + 1)
					if (!after || !BOXES.has(after.type.name)) return false
					if (top.type.name !== 'paragraph' || top.content.size) return true
					return editor.commands.command(({ tr }) => {
						tr.delete(start, start + top.nodeSize)
						tr.setSelection(Selection.near(tr.doc.resolve(start), 1))
						return true
					})
				}
				// the end of a line (a title, a name): the next part doesn't join it
				if ($from.parent.type.spec.isolating) return true
				// the end of a suspect: the next suspect doesn't join it
				if (top.type.name === 'suspectList' && $from.depth === 3 && $from.index(2) === $from.node(2).childCount - 1) return true
				// the end of a box's last line: nothing to pull in from below
				if (!BOXES.has(top.type.name)) return false
				for (let depth = $from.depth - 1; depth >= 1; depth--) {
					if ($from.index(depth) < $from.node(depth).childCount - 1) return false
				}
				return true
			},
			// Enter on an empty last paragraph of a suspect starts the next suspect; on an empty
			// suspect at the end of the list, it leaves the list for a paragraph below.
			Enter: () => {
				const { selection, schema } = editor.state
				const { $from } = selection
				if (!selection.empty || $from.depth !== 3 || $from.node(1).type.name !== 'suspectList') return false
				if ($from.parent.type.name !== 'paragraph' || $from.parent.content.size) return false
				const list = $from.node(1), suspect = $from.node(2), start = $from.before(1)
				if ($from.index(2) < suspect.childCount - 1) return editor.commands.splitBlock()
				if (blank(suspect) && $from.index(1) === list.childCount - 1) {
					const end = start + list.nodeSize
					return editor.commands.command(({ tr }) => {
						tr.insert(end, schema.nodes.paragraph.create())
						if (list.childCount === 1) tr.delete(start, end)
						else tr.delete($from.before(2), $from.after(2))
						tr.setSelection(TextSelection.create(tr.doc, tr.mapping.map(end, -1) + 1))
						tr.scrollIntoView()
						return true
					})
				}
				return editor.commands.command(({ tr }) => {
					let after = $from.after(2)
					if (suspect.childCount > 2) {
						tr.delete($from.before(3), $from.after(3))
						after = tr.mapping.map(after)
					}
					tr.insert(after, newSuspect(schema))
					tr.setSelection(TextSelection.create(tr.doc, after + 2))
					tr.scrollIntoView()
					return true
				})
			},
		}
	},
})

// ---------------------------------------------------------------- an entry's style
//
// While the cursor is in a journal entry, the toolbar's Entry group has a button for each style
// an entry can take: journal's own, and each style in styles.json that is like it (casebook).
// A click gives the entry that style.

export async function loadEntryStyles() {
	let styles = ['journal', 'casebook']
	try {
		styles = (await (await api('GET', '/api/entry-styles')).json()).styles
	} catch {} // (the two the editor comes with, then)
	$('entry-tools').append(...styles.map(name => {
		const button = Object.assign(document.createElement('button'), {
			type: 'button', textContent: name[0].toUpperCase() + name.slice(1).replace(/[_-]/g, ' '),
			title: name === 'journal' ? 'A plain journal entry' : `This entry in the ${name} style (styles.json)`,
		})
		button.dataset.entryStyle = name
		button.addEventListener('click', () => setEntryStyle(name))
		return button
	}))
}

// the entry the cursor is in: { pos, node }, or null
function entryHere() {
	const { $from } = editor.state.selection
	for (let depth = $from.depth; depth > 0; depth--) {
		if ($from.node(depth).type.name === 'journal') return { pos: $from.before(depth), node: $from.node(depth) }
	}
	return null
}

function setEntryStyle(name) {
	const entry = entryHere()
	if (!entry) return false
	const style = name === 'journal' ? null : name
	if (entry.node.attrs.style === style) return true
	return editor.chain().focus().command(({ tr }) => {
		tr.setNodeAttribute(entry.pos, 'style', style)
		return true
	}).run()
}

export function refreshEntryTools() {
	const entry = entryHere()
	$('entry-tools').hidden = !entry
	if (!entry) return
	const current = entry.node.attrs.style || 'journal'
	for (const button of $('entry-tools').querySelectorAll('[data-entry-style]')) {
		button.classList.toggle('active', button.dataset.entryStyle === current)
	}
}

// ---------------------------------------------------------------- the Insert menu
//
// What its items add (all but Footnote: see footnotes.js). label: what the status bar calls
// the block the cursor is in; active: whether it is in one; run: add one. (An entry in a style
// other than casebook, set in the file, is a journal entry here.)

export const INSERTS = {
	message: {
		label: 'Message',
		active: e => e.isActive('message'),
		run: () => insertBox('message'),
	},
	journal: {
		label: 'Journal entry',
		active: e => e.isActive('journal') && !e.isActive('journal', { style: 'casebook' }),
		run: () => insertBox('journal'),
	},
	casebook: {
		label: 'Casebook entry',
		active: e => e.isActive('journal', { style: 'casebook' }),
		run: () => insertBox('casebook'),
	},
	suspects: {
		label: 'Suspect list',
		active: e => e.isActive('suspectList'),
		run: () => insertBox('suspects'),
	},
	code: {
		label: 'Code block',
		active: e => e.isActive('codeBlock'),
		run: () => insertBox('code'),
	},
	figure: {
		label: 'Picture',
		active: e => e.isActive('figure'),
		run: () => $('picture-file').click(),
	},
	figures: {
		label: 'Pictures side by side',
		active: e => e.isActive('figureRow'),
		run: () => $('pictures-file').click(),
	},
	dinkus: {
		label: 'Dinkus',
		active: e => e.isActive('horizontalRule'),
		run: e => {
			const { $from } = e.state.selection
			// in body text or a header it goes at the cursor; in a box or caption, below it
			if ($from.depth <= 1 && ($from.depth === 0 || $from.parent.type.name === 'paragraph' || $from.parent.type.name === 'heading'))
				return e.chain().focus().setHorizontalRule().run()
			return e.chain().focus().insertContentAt($from.after(1), { type: 'horizontalRule' }).run()
		},
	},
}

export function insert(key) {
	if (inFootnote()) return say('Pictures and dinkuses go in the text, not in a footnote.'), false
	return INSERTS[key].run(editor)
}
