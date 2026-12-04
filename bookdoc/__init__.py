"""The book's documents: the saved XML (the master copy), and everything made from it.

	documents    the documents folder: a folder per document, by ID; its name and sender colors
	versions    each document's saved versions: the documents folder is a Git repository
	compare     two versions of a document compared word by word
	xmlformat   a document's file format (see its description there): XML -> blocks -> XML
	format      a document as HTML, as the editor has it: HTML -> blocks -> HTML
	typography  quotes, edge spaces and hyphens, as text is written out
	styles      styles.json, and the old folder-wide senders.json (read only to migrate old files)
	pictures    pictures in the documents folder, and rows of them
	export      the layout the RTF and .docx exports share
	rtf, docx   those exports
	markdown    the Markdown export, for reading
	css         the editor's CSS, and book.css for reading documents from disk
	printpage   the page to print or save as PDF

Everything used from outside is here, so `import bookdoc` is all that is needed.
"""
from .styles import SENDERS_FILE, clean_senders, column_width, journal_styles, load_senders, load_styles, sender_key, text_color_on
from .typography import plain_edge_spaces, space_quotes
from .pictures import image_info, load_picture, picture_width, row_widths, store_image
from .format import (
	BOOK_CSS, BOOK_CSS_HREF, UnknownContent, blocks_to_html, body_of, document_html, editor_text, footnote_numbers,
	parse_document, parse_html, senders_of, senders_script)
from .xmlformat import DOC_FORMAT, UnreadableDocument, blocks_to_xml, document_xml, parse_xml, read_document
from . import documents, compare, versions
from .rtf import html_to_rtf, to_rtf
from .docx import DOCX_TYPE, html_to_docx, to_docx
from .markdown import to_markdown
from .css import book_css, to_css
from .printpage import printable_html
