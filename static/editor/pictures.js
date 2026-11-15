import { Node } from '@tiptap/core'
import { Plugin, Selection, TextSelection } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { $, api, docId, editor, newBlockRange, say } from './common.js'
import { columnInches, layOutRow, learnRatio, ratioOf, sameHeightWidths, setRowWidths } from './picture-layout.js'
import { figureView } from './picture-view.js'

// Pictures with captions, alone or side by side in a row; adding them; and the Picture group
// on the toolbar.

// Pictures side by side: a row of pictures, each with its own caption and width, their bottoms
// and captions lined up (div.figure-row in bookdoc.to_css; layOutRow). A row of one picture is
// just that picture, so a row left with one (or none) is tidied away.
export const FigureRow = Node.create({
	name: 'figureRow',
	group: 'block',
	content: 'figure+',
	isolating: true,
	selectable: false,
	// (the layout written on save, as the row's style, is worked out afresh each time: layOutRow)
	parseHTML: () => [{ tag: 'div.figure-row' }],
	renderHTML: () => ['div', { class: 'figure-row' }, 0],
	// A view of its own, which lays the row out as its pictures load and change, and leaves alone
	// the layout a picture's handle sets while dragging (see Figure): ProseMirror would otherwise
	// redraw the row as it was as the mouse moves.
	addNodeView() {
		return ({ node }) => {
			const dom = Object.assign(document.createElement('div'), { className: 'figure-row' })
			let current = node
			layOutRow(dom, node)
			// (a picture's load doesn't bubble, so it is caught on the way down)
			dom.addEventListener('load', event => {
				if (event.target.tagName !== 'IMG') return
				learnRatio(event.target)
				layOutRow(dom, current)
			}, true)
			return {
				dom,
				contentDOM: dom,
				update: next => {
					if (next.type.name !== 'figureRow') return false
					current = next
					layOutRow(dom, next)
					return true
				},
				ignoreMutation: mutation => mutation.type === 'attributes' && mutation.target === dom,
			}
		}
	},
	addProseMirrorPlugins() {
		return [new Plugin({
			appendTransaction: (transactions, oldState, state) => {
				if (!transactions.some(tr => tr.docChanged)) return null
				const tr = state.tr
				state.doc.forEach((node, offset) => {
					if (node.type.name !== 'figureRow' || node.childCount > 1) return
					const from = tr.mapping.map(offset), to = tr.mapping.map(offset + node.nodeSize)
					tr.replaceWith(from, to, node.firstChild ? node.firstChild : state.schema.nodes.paragraph.create())
				})
				return tr.docChanged ? tr : null
			},
		})]
	},
})

// A picture with a caption. The caption is the node's text; the picture is an attribute.
export const Figure = Node.create({
	name: 'figure',
	group: 'block',
	content: 'inline*',
	defining: true,
	isolating: true,
	addAttributes() {
		// width: inches, as chosen with the resize handle; null for the picture's own size
		return { src: { default: null }, width: { default: null } }
	},
	parseHTML: () => [{
		tag: 'figure',
		contentElement: 'figcaption',
		getAttrs: element => {
			const image = element.querySelector('img')
			const width = /^([\d.]+)in$/.exec(image?.style.width || '')
			return { src: image?.getAttribute('src'), width: width ? Number(width[1]) : null }
		},
	}],
	renderHTML: ({ node }) => ['figure',
		['img', { src: node.attrs.src, style: node.attrs.width ? `width: ${node.attrs.width}in` : null }],
		['figcaption', 0]],
	// The caption is optional. While it is empty and the cursor is elsewhere it takes up no
	// room; clicking the picture puts the cursor in it, which opens it up for typing.
	addNodeView: () => figureView,
	// Marks the picture the cursor is in, so its caption line and Remove button can show.
	addProseMirrorPlugins() {
		return [new Plugin({
			props: {
				decorations(state) {
					const { $from } = state.selection
					if ($from.parent.type.name !== 'figure') return null
					const pos = $from.before()
					return DecorationSet.create(state.doc, [
						Decoration.node(pos, pos + $from.parent.nodeSize, { class: 'active' }),
					])
				},
			},
		})]
	},
	addKeyboardShortcuts() {
		const inCaption = () => this.editor.state.selection.$from.parent.type.name === 'figure'
		// The browser's own up/down can't step into a caption that is taking up no room, nor
		// past the picture above one, so the arrow keys are handled here: moving onto a
		// picture lands in its caption, and moving on from the caption leaves the picture.
		const arrow = direction => () => {
			const { state, view } = this.editor
			const { selection, doc } = state
			const { $from } = selection
			if (!selection.empty || $from.depth === 0) return false
			if (inCaption()) {
				// out past the picture, or past the whole row it sits in (left and right go along the row)
				const edge = doc.resolve(direction < 0 ? $from.before(1) : $from.after(1))
				view.dispatch(state.tr.setSelection(Selection.near(edge, direction)).scrollIntoView())
				return true
			}
			if (!view.endOfTextblock(direction < 0 ? 'up' : 'down')) return false
			const neighbor = doc.maybeChild($from.index(0) + direction)
			if (!neighbor || (neighbor.type.name !== 'figure' && neighbor.type.name !== 'figureRow')) return false
			let start = direction < 0 ? $from.before(1) - neighbor.nodeSize : $from.after(1)
			let figure = neighbor
			if (neighbor.type.name === 'figureRow') {
				// into a row: the first picture's caption going down, the last one's going up
				figure = direction > 0 ? neighbor.firstChild : neighbor.lastChild
				start = direction > 0 ? start + 1 : start + neighbor.nodeSize - 1 - figure.nodeSize
			}
			return this.editor.commands.setTextSelection(start + 1 + figure.content.size)
		}
		// Left and right along a row: from the start of a caption to the end of the one before it,
		// from the end to the start of the next. (The browser's own arrows can't, when the caption
		// to go to is empty and taking up no room.) Elsewhere in a caption they are the browser's.
		const along = direction => () => {
			const { selection } = this.editor.state
			const { $from } = selection
			if (!inCaption() || !selection.empty || $from.node(-1).type.name !== 'figureRow') return false
			const atEdge = direction < 0 ? $from.parentOffset === 0 : $from.parentOffset === $from.parent.content.size
			const beside = $from.index(-1) + direction
			if (!atEdge || beside < 0 || beside >= $from.node(-1).childCount) return false
			return this.editor.commands.setTextSelection(direction < 0 ? $from.before() - 1 : $from.after() + 1)
		}
		return {
			ArrowUp: arrow(-1),
			ArrowDown: arrow(1),
			ArrowLeft: along(-1),
			ArrowRight: along(1),
			// Enter leaves the caption for a new paragraph below (rather than splitting the picture in two).
			Enter: () => {
				if (!inCaption()) return false
				const after = this.editor.state.selection.$from.after(1) // after the row, for a picture in one
				return this.editor.chain()
					.insertContentAt(after, { type: 'paragraph' })
					.setTextSelection(after + 1)
					.run()
			},
			// Backspace at the start of the caption removes the picture only once the caption is empty.
			Backspace: () => {
				const { selection } = this.editor.state
				if (!inCaption() || !selection.empty || selection.$from.parentOffset > 0) return false
				if (selection.$from.parent.content.size > 0) return true
				const pos = selection.$from.before()
				const size = selection.$from.parent.nodeSize
				// in a row, the picture just leaves it (FigureRow tidies a row left with one)
				if (selection.$from.node(-1).type.name === 'figureRow') return this.editor.commands.command(({ tr }) => {
					tr.delete(pos, pos + size)
					tr.setSelection(Selection.near(tr.doc.resolve(Math.min(pos, tr.doc.content.size)), -1))
					return true
				})
				return this.editor.commands.command(({ tr }) => {
					tr.replaceWith(pos, pos + size, this.editor.schema.nodes.paragraph.create())
					tr.setSelection(TextSelection.create(tr.doc, pos + 1))
					return true
				})
			},
		}
	},
})

// A picture file stored in the open document's folder; its src, or null (and a message) if it can't be.
async function uploadPicture(file) {
	try {
		const response = await api('POST', `/api/image?doc=${docId}&name=${encodeURIComponent(file.name || 'picture')}`, file)
		return (await response.json()).src
	} catch (error) {
		say(error.status === 415 ? 'Only PNG and JPEG pictures can be used' : `Could not add picture: ${error.message}`, true)
		return null
	}
}

// Pictures side by side: beside the picture the cursor is in (alone, it becomes a row with
// them; in a row, they join it after it), or else a new row of their own below the block the
// cursor is in. The cursor goes to the first new picture's caption.
export async function addPicturesSideBySide(files) {
	const srcs = (await Promise.all(files.map(uploadPicture))).filter(Boolean)
	if (!srcs.length) return false
	const { state } = editor
	const { $from } = state.selection
	const { figure, figureRow } = state.schema.nodes
	const pictures = srcs.map(src => figure.create({ src }))
	return editor.chain().focus().command(({ tr }) => {
		let first // where the first new picture goes
		// (a row the pictures join starts again with all its pictures one height, filling the column)
		if ($from.parent.type === figure && $from.node(-1).type === figureRow) {
			const start = $from.before(-1)
			$from.node(-1).forEach((each, offset) => tr.setNodeMarkup(start + 1 + offset, null, { ...each.attrs, width: null }))
			first = $from.after()
			tr.insert(first, pictures)
		} else if ($from.parent.type === figure) {
			const pos = $from.before()
			const alone = figure.create({ ...$from.parent.attrs, width: null }, $from.parent.content)
			tr.replaceWith(pos, pos + $from.parent.nodeSize, figureRow.create(null, [alone, ...pictures]))
			first = pos + 1 + $from.parent.nodeSize
		} else {
			const { from, to } = newBlockRange(state.selection)
			tr.replaceWith(from, to, pictures.length > 1 ? figureRow.create(null, pictures) : pictures[0])
			first = pictures.length > 1 ? from + 1 : from
		}
		tr.setSelection(TextSelection.create(tr.doc, first + 1))
		return true
	}).run()
}

// Upload a picture file to the documents folder, then put it in the document below the
// block the cursor is in (or in place of that block, if it is an empty paragraph).
export async function addPicture(file) {
	const src = await uploadPicture(file)
	if (!src) return false
	const { state } = editor
	const figure = state.schema.nodes.figure.create({ src })
	return editor.chain().focus().command(({ tr }) => {
		const { from, to } = newBlockRange(state.selection)
		tr.replaceWith(from, to, figure)
		tr.setSelection(TextSelection.create(tr.doc, from + 1)) // cursor in the caption
		return true
	}).run()
}

export function pictureFiles(dataTransfer) {
	return [...(dataTransfer?.files || [])].filter(file => file.type.startsWith('image/'))
}

// ---------------------------------------------------------------- the Picture group
//
// Shown while the cursor is in a picture's caption. For a picture in a row: Same height (the
// row's other pictures made the height of this one) and Full width (all one height, filling
// the column). For a picture alone: Full width (as wide as the column) and Own size.

// The picture the cursor is in, and its row if it is in one:
// { pos, node, row: { pos, node, index (of the picture in the row) } }.
function pictureHere() {
	const { $from } = editor.state.selection
	if ($from.parent.type.name !== 'figure') return null
	const row = $from.node(-1).type.name === 'figureRow'
		? { pos: $from.before(-1), node: $from.node(-1), index: $from.index(-1) }
		: null
	return { pos: $from.before(), node: $from.parent, row }
}

export function refreshPictureTools() {
	const here = pictureHere()
	$('picture-tools').hidden = !here
	if (!here) return
	const { row } = here
	$('picture-same-height').hidden = !row
	$('picture-own-size').hidden = !!row
	$('picture-full-width').title = row
		? 'The pictures in this row all one height, filling the column'
		: 'The picture as wide as the column'
	if (row) {
		const widths = [], ratios = []
		row.node.forEach(figure => {
			widths.push(figure.attrs.width)
			ratios.push(ratioOf(figure))
		})
		const automatic = !widths.every(Boolean) // all one height already (see layOutRow)
		const heights = widths.map((width, index) => width / ratios[index])
		const even = automatic || Math.max(...heights) - Math.min(...heights) < 0.03
		$('picture-same-height').classList.toggle('active', even)
		$('picture-full-width').classList.toggle('active', automatic)
	} else {
		const { width } = here.node.attrs
		$('picture-own-size').classList.toggle('active', !width)
		$('picture-full-width').classList.toggle('active', !!width && width >= columnInches())
	}
}

export function pictureSameHeight() {
	const here = pictureHere()
	if (here?.row) setRowWidths(here.row.pos, sameHeightWidths(here.row))
}

export function pictureFullWidth() {
	const here = pictureHere()
	if (!here) return
	if (here.row) return setRowWidths(here.row.pos, null)
	editor.view.dispatch(editor.state.tr.setNodeMarkup(here.pos, null, { ...here.node.attrs, width: columnInches() }))
}

export function pictureOwnSize() {
	const here = pictureHere()
	if (here && !here.row) editor.view.dispatch(editor.state.tr.setNodeMarkup(here.pos, null, { ...here.node.attrs, width: null }))
}
