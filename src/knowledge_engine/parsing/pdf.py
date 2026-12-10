"""PDF. Sections come from the document's outline (bookmarks); page numbers are physical, as a PDF viewer counts them."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pypdfium2 as pdfium

from .document import Block, ParsedDocument, ParseError, divide

VERSION = "1"  # change it when the same file would give different passages

_SKIPPED_SECTIONS = {"table of contents", "contents", "preface", "index"}
_SPACE = re.compile(r"\s+")
# "Section 41", "42 Chapter 1: X", "41", "iv"
_FOOTER = re.compile(r"^(?:\d{1,4}|[ivxlc]{1,6})(?:\s+\S.{0,110})?$|^.{1,110}\S\s+(?:\d{1,4}|[ivxlc]{1,6})$")
_SPACED_HEADING = re.compile(r"^C h a p t e r \d+\s*$|^A p p e n d i x [A-Z]\s*$")
_BULLET = re.compile(r"^(?:[•▪◦●\-–]|\d{1,2}\.|[a-z]\.)\s")


def parse(data: bytes, file_name: str, remove_title_prefix: str = "") -> ParsedDocument:
    """`remove_title_prefix`: a word that starts every title, such as the vendor's name."""
    if b"%%EOF" not in data[-4096:]:
        raise ParseError("is incomplete: its end is missing")  # otherwise its first pages would pass for the whole
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as e:
        raise ParseError("is password-protected" if "password" in str(e).lower() else "is damaged") from e
    try:
        return _parse(pdf, file_name, remove_title_prefix)
    finally:
        pdf.close()


def _normalize(text: str) -> str:
    return _SPACE.sub(" ", unicodedata.normalize("NFKC", text)).strip().lower()


def _title(pdf: pdfium.PdfDocument, file_name: str, prefix: str) -> str:
    title = (pdf.get_metadata_dict().get("Title") or "").strip()
    if not title:
        return Path(file_name).stem
    title = re.sub(r"\s*-\s*\((?:English|en)\)\s*$", "", title)
    if prefix:
        title = re.sub(rf"^{re.escape(prefix)}\s+", "", title)
    return unicodedata.normalize("NFKC", title)


def _clean_lines(text: str) -> list[str]:
    """Lines without the footer. Trailing spaces are kept: they mark lines that wrap."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\x02", "").replace("\xad", "").replace("￾", "").replace("\xa0", " ")
    lines = [line for line in text.split("\n") if line.strip()]
    if lines and _FOOTER.match(lines[-1].strip()):
        lines.pop()
    return [line for line in lines if not _SPACED_HEADING.match(line.strip())]


def _paragraphs(lines: list[str]) -> list[str]:
    """Join wrapped lines. Headings, table cells and bullets stay separate."""
    paragraphs: list[str] = []
    current, previous = "", ""
    for line in lines:
        text = _SPACE.sub(" ", line).strip()
        if current and previous.endswith(" ") and not current.endswith((".", ":", "?", "!")) and not _BULLET.match(text):
            current = f"{current} {text}"
        else:
            if current:
                paragraphs.append(current)
            current = text
        previous = line
    if current:
        paragraphs.append(current)
    return paragraphs


def _parse(pdf: pdfium.PdfDocument, file_name: str, title_prefix: str) -> ParsedDocument:
    pages = len(pdf)
    sections: list[str] = []                        # "Chapter 1: Mappings > Defining a mapping"
    skipped: list[bool] = []
    headings: dict[int, list[tuple[str, int]]] = {}  # page -> [(heading, section)]
    path: list[str] = []
    skip = False
    for bookmark in pdf.get_toc(max_depth=8):
        target = bookmark.get_dest()
        page = target.get_index() if target is not None else None
        heading = unicodedata.normalize("NFKC", bookmark.get_title() or "").strip()
        if page is None or not heading or not 0 <= page < pages:
            continue
        del path[bookmark.level:]
        path.append(heading)
        if bookmark.level == 0:
            skip = _normalize(heading) in _SKIPPED_SECTIONS
        headings.setdefault(page, []).append((heading, len(sections)))
        sections.append(" > ".join(path))
        skipped.append(skip)

    blocks: list[Block] = []
    section = -1
    for number in range(min(headings, default=0), pages):  # nothing before the first heading: cover and copyright
        page = pdf[number]
        text_page = page.get_textpage()
        lines = _clean_lines(text_page.get_text_bounded())
        text_page.close()
        page.close()

        starts = _heading_lines(headings.get(number, []), lines)
        cuts = [(0, section), *starts, (len(lines), None)]
        for (start, section_here), (end, _) in zip(cuts, cuts[1:]):
            if not (section_here >= 0 and skipped[section_here]):
                blocks += [Block(section_here, p, number + 1) for p in _paragraphs(lines[start:end])]
            section = section_here
    return ParsedDocument(_title(pdf, file_name, title_prefix), divide(blocks, sections), pages)


def _heading_lines(headings: list[tuple[str, int]], lines: list[str]) -> list[tuple[int, int]]:
    """[(line where the section starts, section)]. A heading that is not found starts where the search had got to."""
    starts: list[tuple[int, int]] = []
    position = 0
    for heading, section in headings:
        target = _normalize(heading)
        found = None
        for i in range(position, len(lines)):
            if _normalize(lines[i]) == target or (
                    i + 1 < len(lines) and _normalize(lines[i] + " " + lines[i + 1]) == target):  # on two lines
                found = i
                break
        if found is None:
            starts.append((position if starts else 0, section))
        else:
            starts.append((found, section))
            position = found + 1
    return sorted(starts, key=lambda s: s[0])
