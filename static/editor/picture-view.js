import { PX_PER_INCH, SMALLEST, columnPixels, layOutRow, learnRatio, measureRow, setRowWidths } from './picture-layout.js'
import { pictureUrl } from './common.js'

const inches = pixels => Math.round(pixels / PX_PER_INCH * 100) / 100 // to the hundredth

// A picture as the editor shows it (the Figure node's view, in pictures.js): the picture and its
// caption, and while it is selected, its ✕, its width box and its resize handle.
export function figureView({ node, editor, getPos }) {
	const dom = document.createElement('figure')
	const frame = document.createElement('div')
	frame.className = 'figure-frame'
	frame.contentEditable = 'false'
	const image = document.createElement('img')
	image.src = pictureUrl(node.attrs.src)
	image.dataset.src = node.attrs.src // as the file has it, which learnRatio goes by
	image.draggable = false
	image.title = 'Click to add or edit the caption'
	if (node.attrs.width) image.style.width = `${node.attrs.width}in`
	image.addEventListener('load', () => learnRatio(image))
	const remove = Object.assign(document.createElement('button'), {
		type: 'button', className: 'figure-remove', textContent: '✕', title: 'Remove picture',
		ariaLabel: 'Remove picture',
	})
	const resize = Object.assign(document.createElement('span'), {
		className: 'figure-resize', title: 'Drag to resize. Double-click: alone, the picture\u2019s own size; in a row, all one height, filling the column.',
	})
	// the width in inches, to type rather than drag
	const size = Object.assign(document.createElement('label'), { className: 'figure-size' })
	const sizeName = document.createElement('span')
	const sizeField = Object.assign(document.createElement('input'), {
		type: 'text', inputMode: 'decimal', spellcheck: false, autocomplete: 'off',
		title: 'Width in inches, then Enter. Up and Down arrows: to the next 0.1in (with Shift, the next 0.5in).',
	})
	size.append(sizeName, sizeField, document.createTextNode('in'))
	frame.append(image, remove, size, resize)
	const caption = document.createElement('figcaption')
	dom.append(frame, caption)

	const current = () => editor.state.doc.nodeAt(getPos())
	const toCaption = event => {
		event.preventDefault()
		editor.chain().focus().setTextSelection(getPos() + 1 + current().content.size).run()
	}
	image.addEventListener('mousedown', toCaption)
	// A click on an empty caption's prompt would otherwise land beside it, not in it.
	caption.addEventListener('mousedown', event => {
		if (current().content.size === 0) toCaption(event)
	})
	// Resizing: the width follows the pointer (both edges move, the picture being centered) and
	// the height follows the width. The style's max_width_in caps it, as the CSS does here.
	// In a row each picture has its own width: resizing one first fixes the others at the
	// widths they are drawn at, so only the one being resized changes; and the row may be
	// no wider than the column.
	// (null too once this view has been replaced: ProseMirror draws a picture afresh when it changes)
	const gone = () => typeof getPos() !== 'number'
	const row = () => {
		if (gone()) return null
		const $pos = editor.state.doc.resolve(getPos())
		if ($pos.parent.type.name !== 'figureRow') return null
		return { pos: $pos.before(), index: $pos.index(), ...measureRow($pos.before()) } // widths as drawn
	}
	// the most this picture may be, in CSS pixels: in a row, what the others leave of the column
	const room = within => columnPixels() - (within
		? within.gaps + within.widths.reduce((sum, width, index) => sum + (index === within.index ? 0 : width), 0)
		: 0)
	// width: CSS pixels, or null (alone: the picture's own size; in a row: all one height, filling it)
	const setWidth = width => {
		const within = row()
		if (!within) {
			editor.view.dispatch(editor.state.tr.setNodeMarkup(getPos(), null, { ...current().attrs, width: width === null ? null : inches(width) }))
		} else if (width === null) {
			setRowWidths(within.pos, null)
		} else {
			within.widths[within.index] = width
			setRowWidths(within.pos, within.widths.map(each => each / PX_PER_INCH))
		}
		setTimeout(() => showSize(true)) // (a picture in a row stays on screen as the row changes)
	}
	// The handle is at the corner that moves as the picture grows, and the drag follows the
	// pointer: the width chosen is the one that puts that corner nearest it. Alone, the picture
	// is centered and its top stays put, so its bottom right corner moves; in a row the bottoms
	// are lined up and the row is centered, so it is the top right corner, which rises as the
	// picture grows (until it is the tallest in the row: then the row grows downwards).
	resize.addEventListener('mousedown', event => {
		event.preventDefault()
		const within = row()
		const scale = image.getBoundingClientRect().width / image.offsetWidth || 1 // the page's zoom
		const startX = event.clientX, startY = event.clientY
		const startWidth = image.offsetWidth, most = room(within)
		const ratio = image.offsetWidth / image.offsetHeight || 1
		// how far the corner has moved (CSS pixels, right and down) with the picture at width w
		const tallest = within ? Math.max(0, ...within.heights.filter((_, index) => index !== within.index)) : 0
		const corner = within
			? w => [(w - startWidth) / 2, Math.max(tallest - w / ratio, 0) - Math.max(tallest - startWidth / ratio, 0)]
			: w => [(w - startWidth) / 2, (w - startWidth) / ratio]
		let width = startWidth
		const follow = move => {
			const x = (move.clientX - startX) / scale, y = (move.clientY - startY) / scale
			let best = Infinity
			for (let w = SMALLEST; w <= most; w++) {
				const [cx, cy] = corner(w)
				const off = (cx - x) ** 2 + (cy - y) ** 2
				if (off < best) [best, width] = [off, w]
			}
			if (!within) {
				image.style.width = `${width}px`
				return
			}
			// the row drawn with this picture at its new width, the others as they were
			const widths = within.widths.map((each, index) => index === within.index ? width : each)
			within.dom.style.gridTemplateColumns = widths.map(each => `minmax(0, ${each}fr)`).join(' ')
			within.dom.style.width = `${widths.reduce((sum, each) => sum + each, 0) + within.gaps}px`
		}
		document.addEventListener('mousemove', follow)
		document.addEventListener('mouseup', () => {
			document.removeEventListener('mousemove', follow)
			if (width !== startWidth) setWidth(within ? width : image.offsetWidth) // alone: as drawn, so within the limit
			else if (within) layOutRow(within.dom, editor.state.doc.nodeAt(within.pos)) // as it was
		}, { once: true })
	})
	resize.addEventListener('dblclick', () => setWidth(null))

	// shows the current width; while the box is being typed in, only when asked (force)
	const showSize = (force = false) => {
		if (gone()) return
		// a compact label (↔): on a narrow picture in a row there's little room
		sizeName.textContent = '↔'
		size.title = row()
			? 'Width of this picture, in inches. Empty: the row\u2019s pictures all one height, filling the column.'
			: 'Width of the picture, in inches. Empty: its own size.'
		if ((force || document.activeElement !== sizeField) && image.offsetWidth) {
			sizeField.value = inches(image.offsetWidth)
		}
	}
	// A width typed or stepped to (CSS pixels), within what the picture may be; false if that
	// is the width it has already.
	const setWidthWithin = pixels => {
		const width = Math.min(Math.max(pixels, SMALLEST), room(row()))
		if (Math.abs(width - image.offsetWidth) < 0.5) return false
		setWidth(width)
		return true
	}
	image.addEventListener('load', () => showSize())
	image.addEventListener('mousedown', () => setTimeout(showSize)) // selected: the box shows
	sizeField.addEventListener('focus', () => { showSize(true); sizeField.select() })
	const applySize = () => {
		if (gone()) return
		const text = sizeField.value.trim()
		if (!text) return setWidth(null)
		const wanted = parseFloat(text)
		if (!(wanted > 0)) return showSize()
		if (!setWidthWithin(wanted * PX_PER_INCH)) showSize(true)
	}
	sizeField.addEventListener('keydown', event => {
		if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
			// up or down to the next whole step (0.1in; with Shift, 0.5in), drawn at once: 1.23
			// goes to 1.3 or 1.2. (Worked in hundredths of an inch, which add up exactly.)
			event.preventDefault()
			const step = event.shiftKey ? 50 : 10
			const now = Math.round(image.offsetWidth / PX_PER_INCH * 100)
			const next = event.key === 'ArrowUp'
				? (Math.floor(now / step) + 1) * step
				: (Math.ceil(now / step) - 1) * step
			setWidthWithin(next / 100 * PX_PER_INCH)
		} else if (event.key === 'Enter') {
			event.preventDefault()
			applySize()
			editor.view.focus()
		} else if (event.key === 'Escape') {
			event.preventDefault()
			showSize()
			editor.view.focus()
		}
	})
	remove.addEventListener('mousedown', event => event.preventDefault())
	remove.addEventListener('click', () => {
		const pos = getPos()
		editor.chain().focus().deleteRange({ from: pos, to: pos + current().nodeSize }).run()
	})
	return {
		dom,
		contentDOM: caption,
		// a new width is drawn here, rather than the view being made afresh, so that the width
		// box keeps the focus while the arrow keys step through sizes
		update: next => {
			if (next.type.name !== 'figure' || next.attrs.src !== node.attrs.src) return false
			image.style.width = next.attrs.width ? `${next.attrs.width}in` : ''
			return true
		},
		stopEvent: event => frame.contains(event.target), // the picture and its button are ours
		ignoreMutation: mutation => !caption.contains(mutation.target),
	}
}
