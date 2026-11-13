import { editor } from './common.js'

// How a row of pictures is laid out, and the measurements on screen it is worked out from.

export const PX_PER_INCH = 96 // CSS pixels: an inch on the page, at 100% zoom
export const SMALLEST = PX_PER_INCH / 2 // the narrowest a picture can be made, in CSS pixels

// Each picture's proportions (width over height) by its src, learnt as it loads: a row whose
// pictures have no widths of their own makes them all one height by these.
const pictureRatios = new Map()
export const learnRatio = image => {
	if (image.naturalHeight) pictureRatios.set(image.dataset.src ?? image.getAttribute('src'), image.naturalWidth / image.naturalHeight)
}
export const ratioOf = figure => pictureRatios.get(figure.attrs.src) || 1

// Lays out a row of pictures by the rule of bookdoc.row_widths. If every picture has its own
// width, those, the row as wide as they are with the gaps between them (and if that would
// overflow the column, max-width shrinks them all in proportion). Otherwise all one height,
// filling the column. Each picture's share is a column of the row's grid: picture above,
// caption below.
export function layOutRow(dom, node) {
	const widths = [], ratios = []
	node.forEach(figure => {
		widths.push(figure.attrs.width)
		ratios.push(ratioOf(figure))
	})
	const own = widths.every(Boolean)
	dom.style.gridTemplateColumns = (own ? widths : ratios).map(share => `minmax(0, ${share}fr)`).join(' ')
	const total = own ? widths.reduce((sum, width) => sum + width, 0) : null
	dom.style.width = own ? `calc(${Math.round(total * 1000) / 1000}in + ${widths.length - 1} * var(--row-gap))` : ''
}

// Gives each picture in the row at pos its width in inches (null for all: all one height,
// filling the column), as one change.
export function setRowWidths(pos, widths) {
	const row = editor.state.doc.nodeAt(pos)
	const tr = editor.state.tr
	row.forEach((figure, offset, index) => {
		const width = widths ? Math.round(widths[index] * 100) / 100 : null
		tr.setNodeMarkup(pos + 1 + offset, null, { ...figure.attrs, width })
	})
	editor.view.dispatch(tr)
}

// The width of the text column, in CSS pixels.
export function columnPixels() {
	const look = getComputedStyle(editor.view.dom)
	return editor.view.dom.clientWidth - parseFloat(look.paddingLeft) - parseFloat(look.paddingRight)
}

export const columnInches = () => Math.floor(columnPixels() / PX_PER_INCH * 100) / 100

// The row of pictures at pos as it is drawn: its element, the room taken by the gaps between
// its pictures, and each picture's width and height, in CSS pixels.
export function measureRow(pos) {
	const dom = editor.view.nodeDOM(pos)
	const images = [...dom.querySelectorAll(':scope > figure > .figure-frame > img')]
	return {
		dom,
		gaps: (images.length - 1) * (parseFloat(getComputedStyle(dom).columnGap) || 0),
		widths: images.map(image => image.offsetWidth),
		heights: images.map(image => image.offsetHeight),
	}
}

// The widths (inches) that make a row's pictures all the height of the one at row.index, as it
// is drawn now; or, if together they would be wider than the column, all one height filling it.
export function sameHeightWidths(row) {
	const { gaps, heights } = measureRow(row.pos)
	const height = heights[row.index] / PX_PER_INCH
	const widths = []
	row.node.forEach(figure => widths.push(height * ratioOf(figure)))
	const room = (columnPixels() - gaps) / PX_PER_INCH
	const total = widths.reduce((a, b) => a + b, 0)
	return total > room ? widths.map(width => width * room / total) : widths
}
