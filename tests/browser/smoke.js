// The editor's browser smoke test, loaded into the editor's page by serve.py (see there).
//
// It works each part of the editor through the page, as a person would (buttons, menus, keys,
// the file inputs), and notes what it sees: the document's blocks, the toolbar and status bar,
// widths of pictures. Each step undoes what it did, so the next starts from the sample again.
// The notes are compared with expected.json; any difference is listed on the page.

const $ = id => document.getElementById(id)
const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
const ed = () => window.bookEditor.editor
const SAMPLE = '5a3b1e00', SEQUEL = '5e9fe100' // the documents' IDs (serve.py)

// the document's top-level blocks, as one line ("heading1 paragraph … footnotes")
const top = () => {
	const names = []
	ed().state.doc.forEach(n => names.push(n.type.name + (n.type.name === 'heading' ? n.attrs.level : '')))
	return names.join(' ')
}
const posOf = text => {
	let at = null
	ed().state.doc.descendants((n, p) => { if (at === null && n.isText && n.text.includes(text)) at = p + n.text.indexOf(text) })
	return at
}
const cursor = (text, offset = 0) => ed().chain().focus().setTextSelection(posOf(text) + offset).run()
const undoAll = () => { while (ed().can().undo()) ed().commands.undo() }
const widths = () => {
	const found = []
	ed().state.doc.descendants(n => { if (n.type.name === 'figure') found.push(n.attrs.width) })
	return found
}
const key = (name, extra = {}) => ed().view.dom.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true, ...extra }))
const insert = kind => document.querySelector(`.menu-list:not(#style-menu) [data-block=${kind}]`).click()
const png = async (w, h) => {
	const canvas = Object.assign(document.createElement('canvas'), { width: w, height: h })
	return new File([await new Promise(r => canvas.toBlob(r, 'image/png'))], `smoke-${w}x${h}.png`, { type: 'image/png' })
}
const choose = async (input, files) => {
	const transfer = new DataTransfer()
	files.forEach(f => transfer.items.add(f))
	$(input).files = transfer.files
	$(input).dispatchEvent(new Event('change'))
	await wait(400)
}
// text typed a character at a time, the way the browser hands typing to the editor
const typeText = text => {
	const view = ed().view
	for (const ch of text) {
		const { from, to } = view.state.selection
		if (!view.someProp('handleTextInput', f => f(view, from, to, ch))) view.dispatch(view.state.tr.insertText(ch, from, to))
	}
}

async function run() {
	const out = {}
	const step = async (name, fn) => {
		try { out[name] = await fn() } catch (error) { out[name] = `ERROR ${error.message}` }
	}
	window.confirm = () => true // "Discard unsaved changes?"
	window.bookEditor.AUTOSAVE.delay = 0 // off, so the steps' changes stay in the editor: the autosave step turns it on
	// settings this browser may have remembered from another run
	if ($('status-zoom').textContent !== '100%') $('zoom-reset').click()
	if ($('smart-quotes-item').getAttribute('aria-checked') !== 'true') $('smart-quotes-item').click()
	if ($('spellcheck-item').getAttribute('aria-checked') !== 'true') $('spellcheck-item').click()

	await step('loaded', () => ({
		file: $('status-file').textContent, words: $('status-words').textContent, top: top(),
		markers: [...document.querySelectorAll('.ProseMirror sup.fnref a')].map(a => a.textContent),
		problems: $('problems-count').textContent, rowGrid: document.querySelector('.ProseMirror .figure-row')?.style.gridTemplateColumns,
		messageStyle: document.querySelector('.ProseMirror div.message')?.getAttribute('style'),
		keepTogether: document.querySelectorAll('.ProseMirror .keep-together').length, spellcheck: ed().view.dom.getAttribute('spellcheck'),
	}))
	await step('styles', async () => {
		const r = {}
		cursor('The last paragraph', 2)
		document.querySelector('#style-menu [data-block=chapter]').click(); await wait(50)
		r.chapter = [top(), $('style-current').textContent, $('status-block').textContent]
		document.querySelector('#style-menu [data-block=body]').click(); await wait(50)
		r.body = [top(), $('style-current').textContent]
		cursor('Day one', 2); await wait(50)
		r.inJournalButton = [$('style-button').disabled, $('style-current').textContent, $('status-block').textContent]
		document.querySelector('#style-menu [data-block=section]').click(); await wait(50)
		r.inJournal = [top(), $('status-message').textContent]
		undoAll()
		return r
	})
	await step('marks', async () => {
		const from = posOf('last paragraph')
		ed().chain().focus().setTextSelection({ from: from - 1, to: from + 5 }).run() // " last " with its spaces
		document.querySelector('[data-mark=bold]').click(); await wait(50)
		const r = { bold: ed().isActive('bold'), boldText: [] }
		ed().state.doc.descendants(n => { if (n.isText && n.marks.some(m => m.type.name === 'bold') && n.text.includes('last')) r.boldText.push(n.text) })
		document.querySelector('[data-mark=code]').click(); await wait(50)
		r.code = [ed().isActive('code'), ed().isActive('bold')]
		r.disabled = [...document.querySelectorAll('[data-mark]')].map(b => b.disabled)
		undoAll()
		return r
	})
	await step('boxes', async () => {
		const r = {}
		for (const kind of ['message', 'journal', 'casebook', 'suspects', 'code', 'dinkus']) {
			cursor('The last paragraph', 0)
			insert(kind); await wait(50)
			r[kind] = [top(), ed().state.selection.$from.parent.type.name, $('status-block').textContent]
			undoAll()
		}
		ed().chain().focus().setTextSelection({ from: posOf('A line'), to: posOf('A paragraph the importer') + 5 }).run()
		insert('journal'); await wait(50)
		r.wrapJournal = [top(), $('problems-count').textContent]
		undoAll()
		ed().chain().focus().setTextSelection({ from: posOf('A line'), to: posOf('A paragraph the importer') + 5 }).run()
		insert('code'); await wait(50)
		r.wrapCode = [top(), ed().state.selection.$from.parent.textContent]
		undoAll()
		cursor('Day one', 0); insert('message'); await wait(50)
		r.inBox = [top(), $('status-message').textContent]
		undoAll()
		return r
	})
	await step('boxEdges', async () => {
		const r = {}
		cursor('The last paragraph', 0); key('Backspace'); await wait(50)
		r.backspaceAfterBox = [top(), ed().state.selection.$from.parent.type.name]
		undoAll()
		cursor('Day one', 0); key('Backspace'); await wait(50)
		r.backspaceJournalStart = [top(), ed().state.selection.$from.parent.type.name, ed().state.selection.$from.parent.textContent.slice(0, 10)]
		undoAll()
		cursor('Day two. Less.', 14); key('Delete'); await wait(50)
		r.deleteJournalEnd = top()
		undoAll()
		cursor('ALICE', 5); key('ArrowRight'); await wait(50)
		r.arrowFromFrom = ed().state.selection.$from.parent.type.name
		key('Enter'); await wait(50)
		r.enterFromTo = ed().state.selection.$from.parent.type.name
		cursor('Bob, see the note', 0); key('Backspace'); await wait(50)
		r.backspaceMessageBody = [top(), ed().state.selection.$from.parent.type.name]
		undoAll()
		return r
	})
	await step('entries', async () => {
		const r = {}
		const at = () => ed().state.selection.$from.parent.type.name
		// each entry's lines, as one line ("heading1 paragraph heading2 paragraph")
		const entries = () => {
			const found = []
			ed().state.doc.forEach(n => {
				if (n.type.name !== 'journal') return
				const lines = []
				n.forEach(line => lines.push(line.type.name + (line.type.name === 'heading' ? line.attrs.level : '')))
				found.push(`${n.attrs.style || 'journal'}: ${lines.join(' ')}`)
			})
			return found
		}
		const menu = () => [...document.querySelectorAll('#style-menu [data-block]')].map(button => button.firstChild.textContent)
		r.sample = entries()
		// in an entry, the Style menu's Chapter and Section are Header and Subheader
		cursor('Day one', 2); await wait(50)
		r.inJournal = [menu(), $('style-button').disabled, $('style-current').textContent, $('status-block').textContent]
		document.querySelector('#style-menu [data-block=chapter]').click(); await wait(50)
		r.header = [entries()[0], $('style-current').textContent, $('status-block').textContent]
		cursor('Day two', 2)
		document.querySelector('#style-menu [data-block=section]').click(); await wait(50)
		r.subheader = [entries()[0], $('style-current').textContent, $('status-block').textContent]
		cursor('Day two', 2)
		document.querySelector('#style-menu [data-block=body]').click(); await wait(50)
		r.backToBody = [entries()[0], $('style-current').textContent, $('status-block').textContent]
		// Ctrl+Alt+1 too; back in the text, the menu is Chapter and Section again
		cursor('Day two', 2); key('1', { ctrlKey: true, altKey: true, code: 'Digit1', keyCode: 49 }); await wait(50)
		r.shortcut = entries()[0]
		cursor('The last paragraph', 2); await wait(50)
		r.outside = [menu(), $('style-current').textContent]
		undoAll()
		// a selection from an entry out into the text takes no style
		ed().chain().focus().setTextSelection({ from: posOf('Day two'), to: posOf('The last paragraph') + 3 }).run(); await wait(50)
		r.acrossTheEdge = $('style-button').disabled
		// a new casebook entry: a journal entry in the casebook style, the cursor in its first line
		cursor('The last paragraph', 0); insert('casebook'); await wait(50)
		r.casebook = [top(), at(), $('status-block').textContent, document.querySelector('[data-mark=bold]').disabled]
		typeText('Case'); await wait(50)
		r.html = ed().getHTML().match(/<div class="journal" data-style="casebook"><p>Case<\/p><\/div>/)?.[0]
		undoAll()
		// in the sample's casebook entry: its header, a subheader further down, and its text
		cursor('Incident', 2); await wait(50)
		r.inCasebookHeader = [$('status-block').textContent, $('style-current').textContent,
			['journal', 'casebook'].map(kind => document.querySelector(`[data-block=${kind}]`).classList.contains('active'))]
		cursor('Later that week', 2); await wait(50)
		r.inCasebookSubheader = $('status-block').textContent
		cursor('He knew', 0); await wait(50)
		r.inCasebook = [$('status-block').textContent, $('style-button').disabled]
		// Backspace at the start of an entry's first line does nothing; at the start of a later
		// header it joins the line before, as anywhere
		cursor('1. The', 0); key('Backspace'); await wait(50)
		r.backspaceCasebookStart = entries()[1]
		cursor('Later that week', 0); key('Backspace'); await wait(50)
		r.backspaceSubheader = entries()[1]
		undoAll()
		// the toolbar's Entry buttons, while the cursor is in an entry, set its style
		const entryTools = () => [$('entry-tools').hidden,
			[...$('entry-tools').querySelectorAll('[data-entry-style]')].map(button => button.textContent + (button.classList.contains('active') ? '*' : ''))]
		cursor('The last paragraph', 0); await wait(50)
		r.entryToolsOutside = $('entry-tools').hidden
		cursor('Day one', 2); await wait(50)
		r.entryTools = entryTools()
		document.querySelector('#entry-tools [data-entry-style=casebook]').click(); await wait(50)
		r.toCasebook = [entries()[0], entryTools()[1], $('status-block').textContent, ed().getHTML().includes('<div class="journal" data-style="casebook"><p>Day one')]
		document.querySelector('#entry-tools [data-entry-style=journal]').click(); await wait(50)
		r.backToJournal = [entries()[0], ed().getHTML().includes('<div class="journal"><p>Day one')]
		undoAll()
		// an empty entry goes with Backspace
		cursor('The last paragraph', 0); insert('journal'); await wait(50)
		r.journal = [top(), at()]
		key('Backspace'); await wait(50)
		r.emptyJournalGoes = top()
		undoAll()
		return r
	})
	await step('suspects', async () => {
		const r = {}
		const at = () => ed().state.selection.$from.parent.type.name
		const suspects = () => {
			const found = []
			ed().state.doc.descendants(n => { if (n.type.name === 'suspect') found.push(`${n.firstChild.textContent}: ${n.attrs.level}, ${n.childCount - 1}`) })
			return found
		}
		const stars = () => [...document.querySelectorAll('.ProseMirror .suspect-stars')].map(s => s.querySelectorAll('.star.on').length)
		r.stars = stars()
		// the unfilled stars show only while the pointer is over the name's line
		r.unfilledHidden = [...document.querySelector('.ProseMirror .suspect-stars').querySelectorAll('.star')].map(s => getComputedStyle(s).visibility)
		cursor('Strong, empirical', 0); await wait(50)
		r.inList = [$('status-block').textContent, $('style-button').disabled, document.querySelector('[data-mark=bold]').disabled]
		cursor('Edwin', 2); await wait(50)
		r.inName = [at(), document.querySelector('[data-mark=bold]').disabled, $('footnote').disabled]
		// a click on a star sets the level
		const second = document.querySelector('.ProseMirror .suspect-stars').querySelectorAll('.star')[1]
		second.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true })); await wait(50)
		r.clickStar = [suspects(), stars(), ed().getHTML().includes('<div class="suspect" data-level="2">')]
		undoAll()
		// a new list: the cursor in the first suspect's name; Enter on through it, and on to the next suspect
		cursor('The last paragraph', 0); insert('suspects'); await wait(50)
		r.newList = [top(), at(), $('status-block').textContent, suspects(), document.querySelector('.suspect-prompt')?.textContent]
		typeText('Ed'); key('Enter'); await wait(50)
		r.enterToText = at()
		typeText('Seen.'); key('Enter'); await wait(50)
		r.enterNewParagraph = suspects()
		key('Enter'); await wait(50)
		r.enterNextSuspect = [suspects(), at()]
		key('Enter'); key('Enter'); await wait(50) // past the empty name, then on the empty suspect's empty line
		r.enterLeaves = [top(), suspects(), at()]
		undoAll()
		// in a list, Suspect list adds a suspect below the cursor's; Backspace takes an empty one away
		cursor('Strong, empirical', 3); insert('suspects'); await wait(50)
		r.addInList = [suspects(), at()]
		key('Backspace'); await wait(50)
		r.backspaceEmpty = [suspects(), ed().state.selection.$from.parent.textContent]
		undoAll()
		// Backspace at the start of a name goes back to the suspect before; Delete at a suspect's end does nothing
		cursor('Sarah', 0); key('Backspace'); await wait(50)
		r.backspaceName = [suspects(), ed().state.selection.$from.parent.textContent]
		cursor('Strong, empirical evidence.', 27); key('Delete'); await wait(50)
		r.deleteSuspectEnd = suspects()
		undoAll()
		// body paragraphs selected go into the new list's first suspect
		ed().chain().focus().setTextSelection({ from: posOf('A line'), to: posOf('A paragraph the importer') + 5 }).run()
		insert('suspects'); await wait(50)
		r.wrap = [top(), suspects(), at()]
		undoAll()
		return r
	})
	await step('footnotes', async () => {
		const r = {}
		cursor('The last paragraph.', 19)
		$('footnote').click(); await wait(80)
		r.added = {
			markers: [...document.querySelectorAll('.ProseMirror sup.fnref a')].map(a => a.textContent),
			notes: document.querySelectorAll('.ProseMirror div.footnote').length, in: ed().state.selection.$from.node(-2)?.type.name,
		}
		key('Enter', { ctrlKey: true }); await wait(80)
		r.back = ed().state.selection.$from.parent.textContent.slice(0, 20)
		undoAll()
		r.undone = document.querySelectorAll('.ProseMirror div.footnote').length
		document.querySelector('.ProseMirror sup.fnref').dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true })); await wait(80)
		r.markerClick = ed().state.selection.$from.parent.textContent
		document.querySelectorAll('.ProseMirror a.fnback')[1].dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true })); await wait(80)
		r.backClick = ed().state.selection.$from.parent.textContent.slice(0, 20)
		cursor('A note of one paragraph', 0); r.inNoteFootnoteDisabled = $('footnote').disabled; await wait(10)
		r.inNoteStatus = $('style-current').textContent
		return r
	})
	await step('footnotesInCode', async () => {
		const r = {}
		const markers = () => [...document.querySelectorAll('.ProseMirror pre sup.fnref a')].map(a => a.textContent)
		const codeHtml = () => /<pre>.*?<\/pre>/s.exec(ed().getHTML())?.[0].replace(/ id="[^"]*"| href="[^"]*"/g, '')
		// the sample's code block already holds one, as a document is read
		r.read = [markers(), codeHtml()]
		cursor('print("a', 3)
		await wait(20); r.enabled = !$('footnote').disabled
		$('footnote').click(); await wait(80)
		r.added = [markers(), [...document.querySelectorAll('.ProseMirror sup.fnref a')].map(a => a.textContent), ed().state.selection.$from.node(-2)?.type.name]
		undoAll()
		// a paragraph with a marker made a code block keeps it
		ed().chain().focus().setTextSelection({ from: posOf('Plain text'), to: posOf('Plain text') + 5 }).run()
		insert('code'); await wait(50)
		r.wrapped = [top().split(' ').slice(0, 4).join(' '), markers(), ed().state.selection.$from.parent.type.name]
		undoAll()
		return r
	})
	await step('flaggedParagraphInNote', async () => {
		const r = {}
		r.before = $('problems-count').textContent
		// a flagged paragraph pasted into a note (here put there directly) has no style to be given: the flag goes
		const { state } = ed()
		let note = null
		state.doc.descendants((n, p) => { if (!note && n.type.name === 'footnote') note = { n, p } })
		const para = state.schema.nodes.paragraph.create({ note: 'Was Arial 11pt, left. Closest style: Body.' }, state.schema.text('A pasted note.'))
		ed().view.dispatch(state.tr.replaceWith(note.p + 1, note.p + note.n.nodeSize - 1, para)); await wait(50)
		let flagged = 0
		ed().state.doc.descendants(n => { if (n.type.name === 'paragraph' && n.attrs.note) flagged++ })
		r.after = [$('problems-count').textContent, flagged, ed().getHTML().includes('A pasted note.')]
		undoAll()
		return r
	})
	await step('pictures', async () => {
		const r = {}
		cursor('A wide picture', 0); await wait(50)
		r.lone = {
			tools: !$('picture-tools').hidden, own: $('picture-own-size').classList.contains('active'),
			full: $('picture-full-width').classList.contains('active'), sameHidden: $('picture-same-height').hidden,
			size: document.querySelector('.ProseMirror figure.active .figure-size input')?.value,
		}
		$('picture-own-size').click(); await wait(50); r.ownSize = widths()
		$('picture-full-width').click(); await wait(50); r.fullWidth = widths()
		undoAll()
		const sizeBox = async (caption, keyName, value) => {
			cursor(caption, 0); await wait(50)
			const field = document.querySelector('.ProseMirror figure.active .figure-size input')
			field.focus()
			if (value !== undefined) field.value = value
			field.dispatchEvent(new KeyboardEvent('keydown', { key: keyName, bubbles: true, cancelable: true })); await wait(150)
			return widths()
		}
		r.loneWidthBox = await sizeBox('A wide picture', 'Enter', '2')
		r.loneArrowUp = await sizeBox('A wide picture', 'ArrowUp')
		r.loneArrowDown = await sizeBox('A wide picture', 'ArrowDown')
		undoAll()
		cursor('Right', 0); await wait(50)
		r.row = { same: $('picture-same-height').classList.contains('active'), full: $('picture-full-width').classList.contains('active'), ownHidden: $('picture-own-size').hidden }
		r.rowWidthBox = [await sizeBox('Right', 'Enter', '0.8'), document.querySelector('.ProseMirror .figure-row').style.gridTemplateColumns, document.querySelector('.ProseMirror .figure-row').style.width]
		r.rowArrowDown = await sizeBox('Right', 'ArrowDown')
		r.rowTooWide = await sizeBox('Right', 'Enter', '9')
		undoAll()
		cursor('Right', 0); await wait(50)
		$('picture-same-height').click(); await wait(50); r.sameHeight = widths()
		$('picture-full-width').click(); await wait(50); r.full = widths()
		undoAll()
		cursor('A wide picture', 0); await wait(50)
		document.querySelector('.ProseMirror figure.active .figure-remove').click(); await wait(50)
		r.removeButton = top()
		undoAll()
		cursor('Left', 0); key('Backspace'); await wait(50)
		r.backspaceEmptyCaption = top()
		undoAll()
		// left and right arrows along a row, from caption to caption (also when the one to go to is empty)
		const caption = () => [ed().state.selection.$from.parent.textContent, ed().state.selection.$from.parentOffset]
		cursor('Right', 0); key('ArrowLeft'); r.leftToLeft = caption()
		cursor('Left', 4); key('ArrowRight'); r.rightToRight = caption()
		cursor('Left', 2); key('ArrowLeft'); r.leftInsideText = caption() // (the browser's own, so not moved here)
		cursor('Left', 0); ed().commands.deleteRange({ from: ed().state.selection.from, to: ed().state.selection.from + 4 })
		cursor('Right', 0); key('ArrowLeft'); r.leftToEmpty = [caption(), ed().state.selection.$from.parent.type.name]
		undoAll()
		return r
	})
	await step('resize', async () => {
		// the corner handle dragged by the given distance (CSS pixels, right and down)
		const drag = async (caption, dx, dy) => {
			cursor(caption, 0); await wait(50)
			const handle = document.querySelector('.ProseMirror figure.active .figure-resize')
			const box = handle.getBoundingClientRect(), x = box.x + 6, y = box.y + 6
			handle.dispatchEvent(new MouseEvent('mousedown', { clientX: x, clientY: y, bubbles: true, cancelable: true }))
			document.dispatchEvent(new MouseEvent('mousemove', { clientX: x + dx, clientY: y + dy, bubbles: true }))
			document.dispatchEvent(new MouseEvent('mouseup', { clientX: x + dx, clientY: y + dy, bubbles: true }))
			await wait(150)
			return widths()
		}
		const r = {}
		r.loneWider = await drag('A wide picture', 50, 33)
		r.loneSmallest = await drag('A wide picture', -400, -300)
		undoAll()
		r.rowNarrower = await drag('Right', -20, 40)
		undoAll()
		cursor('A wide picture', 0); await wait(50)
		document.querySelector('.ProseMirror figure.active .figure-resize').dispatchEvent(new MouseEvent('dblclick', { bubbles: true }))
		await wait(50)
		r.doubleClick = widths()
		undoAll()
		return r
	})
	await step('addPictures', async () => {
		const r = {}
		cursor('The last paragraph', 0)
		await choose('picture-file', [await png(40, 20)])
		r.one = [top(), ed().state.selection.$from.parent.type.name]
		undoAll()
		cursor('A wide picture', 0)
		await choose('pictures-file', [await png(20, 40), await png(30, 30)])
		r.besideLone = [top(), widths()]
		undoAll()
		cursor('Right', 0)
		await choose('pictures-file', [await png(20, 40)])
		r.joinRow = [top(), widths()]
		undoAll()
		cursor('The last paragraph', 0)
		await choose('pictures-file', [await png(20, 40), await png(30, 30)])
		r.newRow = top()
		undoAll()
		const transfer = new DataTransfer()
		transfer.items.add(await png(50, 25))
		cursor('The last paragraph', 0)
		ed().view.dom.dispatchEvent(new ClipboardEvent('paste', { clipboardData: transfer, bubbles: true, cancelable: true })); await wait(400)
		r.paste = top()
		undoAll()
		return r
	})
	await step('problems', async () => {
		const r = { count: $('problems-count').textContent, items: document.querySelectorAll('#problem-list li').length }
		document.querySelector('#problem-list li .problem-go').click(); await wait(50)
		r.goTo = ed().state.selection.$from.parent.textContent.slice(0, 25)
		document.querySelector('#problem-list li > button:last-child').click(); await wait(50)
		r.dismissed = [$('problems-count').textContent, $('problems').hidden]
		undoAll(); await wait(50)
		r.back = $('problems-count').textContent
		return r
	})
	await step('senders', async () => {
		$('senders').click(); await wait(50)
		const r = {
			open: $('senders-dialog').open,
			rows: [...document.querySelectorAll('#sender-rows .sender-row')].map(row => [row.children[0].value, row.children[1].value, row.children[2].textContent]),
		}
		$('sender-add').click(); r.added = document.querySelectorAll('#sender-rows .sender-row').length
		$('senders-cancel').click(); await wait(50)
		r.closed = !$('senders-dialog').open
		return r
	})
	await step('toggles', async () => {
		const r = {}
		$('smart-quotes').click(); r.quotesOff = [$('smart-quotes').textContent, $('smart-quotes-item').getAttribute('aria-checked')]
		$('smart-quotes').click(); r.quotesOn = $('smart-quotes').textContent
		$('spellcheck-item').click(); r.spellOff = [ed().view.dom.getAttribute('spellcheck'), $('status-message').textContent]
		$('spellcheck-item').click(); r.spellOn = ed().view.dom.getAttribute('spellcheck')
		$('zoom-in').click(); r.zoomIn = $('status-zoom').textContent
		$('zoom-out').click(); $('zoom-out').click(); r.zoomOut = $('status-zoom').textContent
		$('zoom-reset').click(); r.zoomReset = $('status-zoom').textContent
		return r
	})
	await step('menus', async () => {
		const [file, insertMenu] = document.querySelectorAll('.menubar .menu')
		file.querySelector('.menu-button').click()
		const r = { fileOpen: !file.querySelector('[role=menu]').hidden }
		insertMenu.querySelector('.menu-button').dispatchEvent(new MouseEvent('mouseenter'))
		r.switched = [file.querySelector('[role=menu]').hidden, !insertMenu.querySelector('[role=menu]').hidden]
		document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
		r.closed = insertMenu.querySelector('[role=menu]').hidden
		return r
	})
	await step('openDialog', async () => {
		$('open').click(); await wait(300)
		const r = { open: $('open-dialog').open, items: [...document.querySelectorAll('#open-list button')].map(b => b.textContent) }
		$('open-dialog').close()
		return r
	})
	await step('dialogKeepsPage', async () => {
		// a dialog opening and closing leaves the page where it was, with the cursor out of view
		const page = document.querySelector('main')
		$('editor').style.paddingBottom = '3000px'
		// (the browser brings the cursor into view as the text takes the focus: the page is scrolled after)
		ed().chain().focus().setTextSelection(1).run(); await wait(100)
		page.scrollTop = 500; await wait(100)
		$('open').click(); await wait(300)
		$('open-dialog').close(); await wait(200)
		const r = { scrolled: page.scrollTop === 500, backInText: document.activeElement.closest('.ProseMirror') !== null }
		page.scrollTop = 0
		$('editor').style.paddingBottom = ''
		return r
	})
	await step('shortcuts', async () => {
		// Ctrl+Shift+E, J and C put the paragraph the cursor is in into a box; H opens the history; P asks for a picture
		const press = (letter, extra = {}) => ed().view.dom.dispatchEvent(new KeyboardEvent('keydown', {
			key: letter.toUpperCase(), code: `Key${letter.toUpperCase()}`, keyCode: letter.toUpperCase().charCodeAt(0), ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true, ...extra }))
		const r = {}, firstWords = ed().state.doc.child(2).textContent.slice(0, 8), before = top()
		for (const [letter, name] of [['e', 'message'], ['j', 'journal'], ['c', 'code']]) {
			cursor(firstWords, 0); press(letter); await wait(50)
			r[name] = top(); undoAll()
		}
		cursor(firstWords, 0)
		press('c', { shiftKey: false, altKey: true }); await wait(50); r.altCLeavesIt = top() === before
		press('h'); await wait(300); r.history = $('history-dialog').open; $('history-dialog').close()
		const click = HTMLInputElement.prototype.click
		HTMLInputElement.prototype.click = function () { r.picture = this.type }
		press('p'); await wait(50)
		HTMLInputElement.prototype.click = click
		return r
	})
	await step('save', async () => {
		await window.bookEditor.save(); await wait(100)
		// the editor's HTML of the sample, saved, is exactly the XML bookdoc writes from the sample
		const saved = await (await fetch(`/documents/${SAMPLE}/document.xml`, { cache: 'no-store' })).text()
		const written = await (await fetch('/api/smoke/sample-as-written')).text()
		return [$('status-message').textContent.replace(/\d{1,2}:\d{2}(:\d{2})?(\s*[AP]M)?/i, 'TIME'), document.title, saved === written ? 'file as written' : saved]
	})
	// a saved document saves itself a moment after the changes stop, and before another document is opened
	await step('autosave', async () => {
		const onDisk = async () => (await fetch(`/documents/${SAMPLE}/document.xml`, { cache: 'no-store' })).text()
		const status = () => $('status-file').textContent
		Object.assign(window.bookEditor.AUTOSAVE, { delay: 200, maxWait: 2000 })
		const r = { before: status() }
		cursor('The last paragraph', 0)
		typeText('Autosaved. ')
		r.typed = [status(), document.title.startsWith('•')]
		await wait(800)
		r.saved = [status(), document.title.startsWith('•'), (await onDisk()).includes('<p>Autosaved. The last paragraph.</p>')]
		undoAll(); await wait(800)
		r.undone = [status(), (await onDisk()).includes('Autosaved.')]
		window.bookEditor.AUTOSAVE.delay = 0 // and before leaving, even with autosave off:
		cursor('The last paragraph', 0)
		typeText('Left. ')
		$('open').click(); await wait(300)
		;[...document.querySelectorAll('#open-list button')].find(b => b.textContent === 'Sequel').click(); await wait(600)
		r.leftFor = [status(), (await onDisk()).includes('<p>Left. The last paragraph.</p>')]
		// the sample back as it was, for the steps after
		await fetch(`/api/doc/${SAMPLE}`, { method: 'PUT', body: await (await fetch('/api/smoke/sample-source')).text() })
		await window.bookEditor.openFile({ id: SAMPLE, name: 'Sample' })
		Object.assign(window.bookEditor.AUTOSAVE, { delay: 0, maxWait: 30000 })
		return r
	})
	// Ctrl+S keeps a version of the document, with a note; with nothing changed since, there's no new one
	await step('saveVersion', async () => {
		const versions = async () => (await (await fetch(`/api/versions/${SAMPLE}`)).json()).versions.map(v => v.message)
		const r = { before: await versions() }
		document.dispatchEvent(new KeyboardEvent('keydown', { key: 's', ctrlKey: true, bubbles: true, cancelable: true }))
		await wait(100)
		r.open = [$('version-dialog').open, document.activeElement === $('version-message')]
		// (the first version also starts the folder's repository, which can take a moment)
		const saying = async start => { for (let t = 0; t < 8000 && $('status-message').textContent === start; t += 50) await wait(50) }
		$('version-message').value = 'First draft'
		$('version-save').click(); await saying('Opened Sample')
		r.saved = [$('version-dialog').open, $('status-message').textContent, await versions()]
		$('save-version').click(); await wait(100)
		$('version-save').click(); await saying(r.saved[1])
		r.again = [$('status-message').textContent, await versions()]
		return r
	})
	// History: an earlier version read as it was (nothing done to it is saved), then back, or restored
	await step('history', async () => {
		const dates = text => text.replace(/[A-Z][a-z]{2} \d{1,2}, \d{4},? \d{1,2}:\d{2}\s?[AP]M/g, 'DATE').replace(/\d{4}-\d\d-\d\d \d\d:\d\d/g, 'DATE').replace(/\d{4}-\d\d-\d\d/g, 'DAY').replace(/\d\d:\d\d [AP]M/g, 'TIME')
		const text = () => ed().state.doc.textContent
		const pick = async () => { $('history').click(); await wait(400); document.querySelector('#history-list button').click(); await wait(600) }
		cursor('The last paragraph', 0); typeText('Changed. ')
		await window.bookEditor.save()
		const r = {}
		$('history').click(); await wait(400)
		r.listed = [...document.querySelectorAll('#history-list li')].map(li => dates(li.textContent))
		$('history-close').click()
		await pick()
		r.viewing = [!$('version-banner').hidden, dates($('version-banner-text').textContent), dates($('status-file').textContent),
			ed().isEditable, text().includes('Changed.'), document.body.classList.contains('viewing-version')]
		ed().commands.insertContent('Not saved. ')
		document.dispatchEvent(new KeyboardEvent('keydown', { key: 's', ctrlKey: true, bubbles: true, cancelable: true })); await wait(100)
		r.changeIgnored = [document.title.startsWith('•'), $('version-dialog').open, $('status-message').textContent]
		$('version-back').click(); await wait(600)
		r.back = [$('version-banner').hidden, text().includes('Changed.'), text().includes('Not saved.'), ed().isEditable]
		await pick()
		$('version-restore').click() // (two versions to keep, which can take a moment)
		for (let t = 0; t < 10000 && !$('version-banner').hidden; t += 50) await wait(50)
		await wait(200)
		r.restored = [$('version-banner').hidden, text().includes('Changed.'), dates($('status-message').textContent),
			(await (await fetch(`/api/versions/${SAMPLE}`)).json()).versions.map(v => dates(v.message))]
		return r
	})
	// versions compared word by word: from History (one ticked: with the text now; two: with each
	// other), and from the banner of a version on show
	await step('compare', async () => {
		const dates = text => text.replace(/[A-Z][a-z]{2} \d{1,2}, \d{4},? \d{1,2}:\d{2}\s?[AP]M/g, 'DATE').replace(/\d{4}-\d\d-\d\d/g, 'DAY').replace(/\d\d:\d\d [AP]M/g, 'TIME')
		const shown = () => [...$('compare-page').children].map(e => [e.className, e.textContent])
		const ticks = () => [...document.querySelectorAll('#history-list input')]
		const r = {}
		$('history').click(); await wait(400)
		ticks()[1].click() // "Before restoring an earlier version", which has "Changed. " in it
		r.oneTicked = [$('history-compare').textContent, $('history-compare').disabled]
		$('history-compare').click(); await wait(800)
		r.withNow = [!$('compare-view').hidden, document.body.classList.contains('comparing'), dates($('compare-title').textContent),
			$('compare-summary').textContent, shown()]
		// the same two as XML, and back: a way of looking, in the address but not a history entry
		const as = () => new URLSearchParams(location.search).get('as')
		r.font = getComputedStyle($('compare-page')).fontFamily
		$('compare-as-xml').click(); await wait(800)
		r.asXml = [as(), $('compare-as-xml').classList.contains('active'), $('compare-summary').textContent, shown()]
		$('compare-as-text').click(); await wait(800)
		r.asText = [as(), $('compare-as-text').classList.contains('active'), $('compare-summary').textContent]
		document.querySelector('#compare-page .unchanged').click()
		r.unfolded = $('compare-page').children.length
		$('compare-close').click(); await wait(800)
		r.closed = [$('compare-view').hidden, getComputedStyle(document.querySelector('main > .page')).display !== 'none']
		$('history').click(); await wait(400)
		ticks()[2].click(); ticks()[0].click()
		r.twoTicked = $('history-compare').textContent
		$('history-compare').click(); await wait(800)
		r.twoVersions = [dates($('compare-title').textContent), $('compare-summary').textContent]
		$('history').click(); await wait(400)
		document.querySelectorAll('#history-list li button')[1].click(); await wait(800)
		$('version-compare').click(); await wait(800)
		r.fromBanner = [dates($('compare-title').textContent), $('compare-summary').textContent, getComputedStyle($('version-banner')).display]
		$('compare-close').click(); await wait(800)
		r.backToVersion = [!$('version-banner').hidden, getComputedStyle($('version-banner')).display !== 'none']
		$('version-back').click(); await wait(800)
		return r
	})
	// a version and a comparison are places of their own: in the address, with Back and Forward
	await step('navigation', async () => {
		const where = () => { // the address, without the smoke test's own parts
			const address = new URLSearchParams(location.search)
			address.delete('smoke'); address.delete('record')
			return address.toString().replace(/[0-9a-f]{40}/g, 'HASH')
		}
		const state = () => [where(), viewingVersion(), !$('compare-view').hidden]
		const viewingVersion = () => document.body.classList.contains('viewing-version')
		const go = async direction => { history[direction](); await wait(900) }
		const r = { start: state() }
		$('history').click(); await wait(400)
		document.querySelector('#history-list input').click()
		$('history-compare').click(); await wait(900)
		r.compared = state()
		await go('back'); r.back = state()
		await go('forward'); r.forward = state()
		$('compare-close').click(); await wait(900)
		r.closed = state()
		$('history').click(); await wait(400)
		document.querySelector('#history-list li button').click(); await wait(900)
		r.version = state()
		await go('back'); r.versionBack = [...state(), ed().isEditable]
		await go('forward'); r.versionForward = state()
		$('version-compare').click(); await wait(900)
		r.versionCompared = state()
		$('compare-close').click(); await wait(900)
		r.versionCompareClosed = state()
		$('version-back').click(); await wait(900)
		r.current = [...state(), ed().isEditable]
		return r
	})
	// opening another document, or a new one, is a place in the browser's history too
	await step('documentNavigation', async () => {
		const where = () => {
			const address = new URLSearchParams(location.search)
			address.delete('smoke'); address.delete('record')
			return [address.toString(), $('doc-name').value]
		}
		const go = async direction => { history[direction](); await wait(900) }
		const r = { start: where() }
		$('open').click(); await wait(400)
		$('editor').style.paddingBottom = '3000px'
		document.querySelector('main').scrollTop = 500 // (scrolled down: a document opened still starts at its top)
		;[...document.querySelectorAll('#open-list button')].find(b => b.textContent === 'Sequel').click(); await wait(900)
		r.opened = where()
		r.atTop = [document.querySelector('main').scrollTop, window.bookEditor.editor.state.selection.from]
		$('editor').style.paddingBottom = ''
		await go('back'); r.back = where()
		await go('forward'); r.forward = where()
		$('new').click(); await wait(600)
		r.newOne = where()
		typeText('Unsaved words.')
		const asked = []
		window.confirm = question => (asked.push(question), false) // "…isn't saved. Discard it?": no
		$('open').click(); await wait(400)
		;[...document.querySelectorAll('#open-list button')].find(b => b.textContent === 'Sample').click(); await wait(900)
		r.kept = [...where(), asked.length, ed().state.doc.textContent]
		window.confirm = () => true
		await go('forward'); r.noForwardMade = where() // (no entry was made for the move that didn't happen)
		await go('back'); r.newBack = where()
		await window.bookEditor.openFile({ id: SAMPLE, name: 'Sample' })
		return r
	})
	// Tools > Check characters: odd characters found and listed by kind, fixed one at a time or
	// all of a kind, and undone; the editor's own (the narrow space between quotes) left alone
	await step('checkCharacters', async () => {
		const c = n => String.fromCodePoint(n)
		const odd = 'Odd.' + c(0xa0) + ' Two. Zero' + c(0x200b) + 'width. Smart' + c(0x92) + 's. don' + c(0xe2) + c(0x20ac) + c(0x2122) + 't. ' +
			c(0xfb01) + 'ne. p' + c(0x430) + 'ss. Quotes ' + c(0x201c) + c(0x202f) + c(0x2018) + 'x' + c(0x2019) + c(0x202f) + c(0x201d) + ' ok.'
		const para = () => { let text = null; ed().state.doc.descendants(n => { if (text === null && n.type.name === 'paragraph' && n.textContent.startsWith('Odd.')) text = n.textContent }); return text }
		const groups = () => [...document.querySelectorAll('#characters-groups h3')].map(h => h.firstChild.textContent.trim())
		cursor('The last paragraph', 0)
		ed().chain().insertContentAt(ed().state.selection.$from.before(), { type: 'paragraph', content: [{ type: 'text', text: odd }] }).run()
		await wait(600) // (edits closer together than this are one step for Undo)
		$('check-characters').click(); await wait(300)
		const r = { shown: [!$('problems').hidden, !$('problems-characters').hidden, $('characters-count').textContent, groups()] }
		r.items = [...document.querySelectorAll('#characters-groups li')].map(li => li.querySelector('span').textContent)
		;[...document.querySelectorAll('#characters-groups li')].find(li => li.textContent.includes('zero-width')).querySelector('button:not(.problem-go)').click(); await wait(600)
		r.fixedOne = [$('characters-count').textContent, para().includes(c(0x200b))]
		;[...document.querySelectorAll('#characters-groups h3')].find(h => h.textContent.startsWith('Look-alike')).querySelector('button').click(); await wait(600)
		r.fixedAll = [$('characters-count').textContent, groups()]
		ed().commands.undo(); ed().commands.undo(); await wait(400)
		r.undone = [$('characters-count').textContent, para() === odd]
		$('characters-close').click()
		r.closed = [$('problems-characters').hidden, $('problems').hidden]
		undoAll(); await wait(200)
		return r
	})
	// a click past a footnote marker that ends a line puts the cursor after it, not before (the
	// browser's own placing of it, before, is stood in for here: a made-up click doesn't move it)
	await step('clickPastMarker', async () => {
		const view = ed().view
		let at = null
		ed().state.doc.descendants((n, p) => { if (at === null && n.type.name === 'footnoteRef') at = p })
		const box = view.nodeDOM(at).getBoundingClientRect(), line = view.coordsAtPos(at + 1)
		const click = x => view.dom.dispatchEvent(new MouseEvent('click', { clientX: x, clientY: (line.top + line.bottom) / 2, bubbles: true, cancelable: true, detail: 1, view: window }))
		ed().commands.setTextSelection(at); click(box.right + 25); await wait(50)
		const r = { right: ed().state.selection.from - at }
		ed().commands.setTextSelection(at); click(box.left - 30); await wait(50)
		r.left = ed().state.selection.from - at
		return r
	})
	// the colors of the sample's senders are its own table: importing another document's brings the
	// new ones (ticked) and, only if ticked, replaces a color that differs; saved with the document
	await step('senderImport', async () => {
		const rows = () => [...document.querySelectorAll('#sender-rows .sender-row')].map(row => [row.children[0].value, row.children[1].value])
		const pick = async file => { $('sender-import-from').value = file; $('sender-import-from').dispatchEvent(new Event('change')); await wait(300) }
		const offered = () => [...document.querySelectorAll('#sender-import-rows label')].map(l => [l.querySelector('input').dataset.name, l.querySelector('input').checked, l.lastChild.textContent])
		const r = {}
		$('senders').click(); await wait(300)
		r.choices = [...$('sender-import-from').options].map(o => o.textContent)
		await pick(SEQUEL)
		r.offered = offered() // BOB is new here (ticked); ALICE has another color there (not ticked)
		$('sender-import-apply').click()
		r.rowsAfterAdd = rows()
		document.querySelector('#senders-save').click(); await wait(300)
		r.table = window.bookEditor.getSenders()
		r.dirty = document.title.startsWith('•')
		$('senders').click(); await wait(300)
		await pick(SEQUEL)
		document.querySelector('#sender-import-rows input').checked = true // ALICE: take the color from there
		$('sender-import-apply').click()
		document.querySelector('#senders-save').click(); await wait(300)
		r.replaced = window.bookEditor.getSenders()
		r.messageStyle = document.querySelector('.ProseMirror div.message')?.getAttribute('style')
		await window.bookEditor.save(); await wait(100)
		// (the colors are kept in senders.txt alone: the document's XML has none)
		r.inFile = await (await fetch(`/documents/${SAMPLE}/senders.txt`, { cache: 'no-store' })).text()
		// the sample back as it was, for the steps after
		await fetch(`/api/doc/${SAMPLE}`, { method: 'PUT', body: await (await fetch('/api/smoke/sample-source')).text() })
		await window.bookEditor.openFile({ id: SAMPLE, name: 'Sample' })
		r.restored = window.bookEditor.getSenders()
		return r
	})
	// File > Export Markdown…: the menu item, and the file the server makes (see bookdoc/markdown.py)
	await step('exportMarkdown', async () => {
		const item = document.querySelector('[data-export="md"]')
		const md = await (await fetch(`/api/export/${SAMPLE}?format=md`, { method: 'POST' })).text()
		const expected = await (await fetch('/api/smoke/sample-as-markdown')).text()
		return [item?.textContent, md === expected ? 'file as written' : md]
	})
	await step('importRtf', async () => {
		const rtf = await (await fetch(`/api/export/${SAMPLE}?format=rtf`, { method: 'POST' })).blob()
		await window.bookEditor.importRtf(new File([rtf], 'Sample.rtf')); await wait(400)
		return {
			summary: $('import-summary').textContent, changed: document.querySelectorAll('#import-fixed li').length, top: top(),
			name: $('doc-name').value, file: $('status-file').textContent, message: $('status-message').textContent,
		}
	})
	await step('sentenceSpaces', async () => {
		// two spaces after a sentence come through an import, and Check characters leaves them be (but not two mid-sentence)
		const rtf = String.raw`{\rtf1\ansi{\fonttbl{\f0\froman Georgia;}}\f0\fs24 One.  Two?\rdblquote   Three  four.\par}`
		await window.bookEditor.importRtf(new File([rtf], 'Spaces.rtf')); await wait(400)
		const r = { text: ed().state.doc.firstChild.textContent }
		$('check-characters').click(); await wait(100)
		r.listed = [...document.querySelectorAll('#characters-groups h3')].map(h => h.firstChild.textContent.trim())
		r.items = document.querySelectorAll('#characters-groups li').length
		$('characters-close').click()
		return r
	})
	await step('newAndName', async () => {
		$('new').click(); await wait(150)
		const r = { top: top(), file: $('status-file').textContent, title: document.title, reportHidden: $('import-report').hidden }
		$('doc-name').value = 'Smoke Test'; $('doc-name').dispatchEvent(new Event('change')); await wait(400)
		r.saved = [$('status-file').textContent, $('status-message').textContent]
		$('doc-name').value = 'Smoke Renamed'; $('doc-name').dispatchEvent(new Event('change')); await wait(400)
		r.renamed = [$('status-file').textContent, $('status-message').textContent, document.title]
		return r
	})
	await step('typing', async () => {
		ed().commands.focus('end')
		typeText(`He said "it's a T-junction" -- then 'yes' --- done "'nested'" ""`)
		const r = { text: ed().state.selection.$from.parent.textContent }
		key('Enter'); await wait(50)
		typeText('***'); await wait(50)
		r.dinkus = top()
		r.keepTogether = document.querySelectorAll('.ProseMirror .keep-together').length
		return r
	})
	await step('changeCase', async () => {
		// Ctrl+Shift+U and L on a selection that runs across bold and italic; the menu items on the word at the cursor
		const press = letter => ed().view.dom.dispatchEvent(new KeyboardEvent('keydown', {
			key: letter.toUpperCase(), code: `Key${letter.toUpperCase()}`, keyCode: letter.toUpperCase().charCodeAt(0), ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true }))
		undoAll()
		ed().commands.focus('end')
		ed().chain().insertContent('<p>Plain <strong>bold</strong> and <em>Straße</em> end</p>').run()
		const para = () => ed().state.selection.$from.parent
		const marks = () => { const m = []; para().forEach(n => m.push(n.marks.map(k => k.type.name).join('+') || '-')); return m.join(' ') }
		const start = ed().state.selection.$from.start()
		ed().commands.setTextSelection({ from: start + 2, to: start + 21 })
		press('u'); await wait(50)
		const r = { upper: para().textContent, marks: marks(), selected: ed().state.doc.textBetween(ed().state.selection.from, ed().state.selection.to) }
		press('l'); await wait(50)
		r.lower = para().textContent
		ed().commands.setTextSelection(start + 13)
		$('uppercase').click(); await wait(50)
		r.wordAtCursor = para().textContent
		ed().commands.undo()
		r.undo = para().textContent
		$('lowercase').click(); await wait(50)
		r.lowercaseItem = para().textContent
		undoAll()
		return r
	})
	await step('findReplace', async () => {
		// Ctrl+H, the three options, Next and Previous, Replace and Replace all (one Undo), a bad regular expression
		const options = ['find-case', 'find-regex', 'find-diacritics']
		for (const id of options) if ($(id).checked) $(id).click() // (remembered from another run)
		undoAll()
		ed().commands.focus('end')
		ed().chain().insertContent('<p>Café cafe CAFÉ it’s Rose rose naıve</p>').run()
		const para = () => ed().state.doc.textContent
		ed().commands.setTextSelection(1)
		document.dispatchEvent(new KeyboardEvent('keydown', { key: 'h', code: 'KeyH', ctrlKey: true, bubbles: true, cancelable: true }))
		const find = (text, replace = '') => {
			$('find-text').value = text; $('find-text').dispatchEvent(new Event('input'))
			$('replace-text').value = replace; $('replace-text').dispatchEvent(new Event('input'))
			return $('find-count').textContent
		}
		const selected = () => ed().state.doc.textBetween(ed().state.selection.from, ed().state.selection.to)
		const r = { open: !$('find-panel').hidden && !$('problems').hidden, focus: document.activeElement.id }
		r.plain = find('cafe')
		$('find-diacritics').click(); r.diacritics = [$('find-count').textContent, find('naive')]
		$('find-case').click(); r.matchCase = [find('cafe'), find('Rose')]
		$('find-case').click(); $('find-diacritics').click()
		r.quote = find("it's")
		r.highlights = [document.querySelectorAll('.ProseMirror .find-match').length, document.querySelectorAll('.ProseMirror .find-match.current').length]
		find('rose')
		$('find-text').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
		r.next = [$('find-count').textContent, selected()]
		$('find-text').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', shiftKey: true, bubbles: true, cancelable: true }))
		r.previous = [$('find-count').textContent, selected()]
		$('find-regex').click()
		r.badRegex = [find('(caf'), $('replace-all').disabled]
		find('(c)af(e|é)', "$2-$1 'x'")
		$('replace-one').click(); await wait(50)
		r.replaceOne = [para(), $('find-count').textContent]
		$('find-case').click(); find('[a-z]+e\\b', '<$&>')
		$('replace-all').click(); await wait(50)
		r.replaceAll = [para(), $('find-count').textContent, $('status-message').textContent]
		ed().commands.undo()
		r.undo = para()
		$('find-close').click()
		r.closed = [!$('find-panel').hidden || !$('problems').hidden, document.querySelectorAll('.ProseMirror .find-match').length]
		for (const id of options) if ($(id).checked) $(id).click()
		undoAll()
		return r
	})
	return out
}

// Where two results differ: [{ path, expected, actual }].
function differences(expected, actual, path = '') {
	if (JSON.stringify(expected) === JSON.stringify(actual)) return []
	if (expected && actual && typeof expected === 'object' && typeof actual === 'object') {
		return [...new Set([...Object.keys(expected), ...Object.keys(actual)])]
			.flatMap(key => differences(expected[key], actual[key], `${path}.${key}`))
	}
	return [{ path: path.slice(1), expected, actual }]
}

function show(result) {
	const panel = Object.assign(document.createElement('div'), { id: 'smoke-result' })
	Object.assign(panel.style, {
		position: 'fixed', top: '8px', right: '8px', zIndex: 10, maxWidth: '520px', maxHeight: '80vh', overflow: 'auto',
		padding: '10px 14px', font: '13px/1.4 system-ui, sans-serif', whiteSpace: 'pre-wrap',
		background: result.ok ? '#e6f4ea' : '#fce8e6', border: `2px solid ${result.ok ? '#188038' : '#c5221f'}`, borderRadius: '6px',
	})
	panel.textContent = result.summary + (result.diffs?.length
		? '\n\n' + result.diffs.map(d => `${d.path}\n  expected: ${JSON.stringify(d.expected)}\n  actual:   ${JSON.stringify(d.actual)}`).join('\n')
		: '')
	document.body.append(panel)
}

async function main() {
	while (!window.bookEditor?.editor) await wait(100) // until the editor has opened the sample
	await wait(500)
	const actual = await run()
	const record = new URLSearchParams(location.search).has('record')
	if (record) await fetch('/api/smoke/expected.json', { method: 'PUT', body: JSON.stringify(actual) })
	const response = await fetch('/api/smoke/expected.json')
	const expected = response.ok ? await response.json() : null
	const diffs = expected ? differences(expected, actual) : null
	const steps = Object.keys(actual).length
	const failed = Object.values(actual).filter(value => typeof value === 'string' && value.startsWith('ERROR')).length
	const ok = !!expected && !diffs.length
	const summary = record ? `Smoke test: ${steps} steps recorded as the expected results`
		: !expected ? `Smoke test: ${steps} steps run, but there is no expected.json to compare with (load ?smoke&record)`
		: ok ? `Smoke test passed: ${steps} steps, all as expected`
		: `Smoke test FAILED: ${diffs.length} difference${diffs.length === 1 ? '' : 's'} from expected.json` + (failed ? ` (${failed} step${failed === 1 ? '' : 's'} threw)` : '')
	window.smokeResult = { ok: ok || record, summary, steps, diffs, actual }
	console.log(summary, diffs || '')
	show(window.smokeResult)
}

main()
