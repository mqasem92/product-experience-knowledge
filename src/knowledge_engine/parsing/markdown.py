"""Markdown. Sections come from headings. Code is kept exactly as written."""
from __future__ import annotations

import re
from pathlib import Path

from markdown_it import MarkdownIt

from .document import Block, ParsedDocument, ParseError, divide

VERSION = "3"  # change it when the same file would give different passages

_FRONT_MATTER = re.compile(r"\A---[ \t]*\n(.*?)\n(?:---|\.\.\.)[ \t]*(?:\n|\Z)", re.DOTALL)
_FRONT_TITLE = re.compile(r"^title:[ \t]*(.+?)[ \t]*$", re.MULTILINE)
_CODE_SPAN = re.compile(r"(`+[^`]*`+)")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\(<?([^)\s>]*)>?[^)]*\)")
# Lists of links to other pages: they answer nothing, but would be found by the words in them.
_SEE_ALSO = {"see also", "related topics", "related information", "related links"}
_LIST_OF_LINKS = re.compile(r"(?:\s*[-*+]\s+\[[^\]]+\]\([^)]*\))+\s*")
_CELL_END = re.compile(r"</t[dh]>\s*(?:<t[dh][^>]*>)?", re.IGNORECASE)
_CELL = re.compile(r"<(t[dh])\b[^>]*>(?:(?!<t[dh]\b).)*?</\1>", re.IGNORECASE | re.DOTALL)
_LINE_END = re.compile(r"<br\s*/?>|</(?:tr|p|li|div|h[1-6])>", re.IGNORECASE)
# Only real HTML: text such as <your-user-name> must stay.
_TAG = re.compile(r"</?(?:a|abbr|article|aside|b|blockquote|caption|center|code|col|colgroup|dd|details|div|dl|dt|em|"
                  r"figcaption|figure|font|footer|h[1-6]|header|hr|i|iframe|img|kbd|li|main|mark|nav|ol|p|picture|pre|"
                  r"s|section|small|source|span|strong|sub|summary|sup|table|tbody|td|tfoot|th|thead|tr|u|ul|video)"
                  r"(?:\s[^>]*)?/?>", re.IGNORECASE)


def parse(data: bytes, file_name: str) -> ParsedDocument:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ParseError("is not UTF-8 text") from None
    if "\0" in text:
        raise ParseError("is not a text file")
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    title = ""
    if front := _FRONT_MATTER.match(text):
        if found := _FRONT_TITLE.search(front.group(1)):
            title = found.group(1).strip("'\"")
        text = text[front.end():]

    tokens = MarkdownIt("commonmark").enable("table").parse(text)
    lines = text.split("\n")
    code_lines = {i for t in tokens if t.type in ("fence", "code_block") and t.map for i in range(*t.map)}

    if not title:
        title = next((_clean(tokens[i + 1].content) for i, t in enumerate(tokens)
                      if t.type == "heading_open" and t.tag == "h1"), "") or Path(file_name).stem

    blocks: list[Block] = []
    sections: list[str] = []
    path: list[tuple[int, str]] = []  # [(heading level, heading)]
    for i, token in enumerate(tokens):
        if token.level != 0 or not token.map:
            continue
        if token.type == "heading_open":
            level, heading = int(token.tag[1]), _clean(tokens[i + 1].content)
            path = [p for p in path if p[0] < level] + [(level, heading)]
            sections.append(" > ".join(h for n, h in path if not (n == 1 and h == title)) or title)
            if heading.lower() not in _SEE_ALSO:
                blocks.append(Block(len(sections) - 1, heading))
        elif (token.type == "bullet_list_open" and path and path[-1][1].lower() in _SEE_ALSO
              and _LIST_OF_LINKS.fullmatch("\n".join(lines[token.map[0]:token.map[1]]))):
            continue
        elif body := _body(lines, range(*token.map), code_lines):
            blocks.append(Block(len(sections) - 1, body, keep_lines=token.type != "paragraph_open"))
    return ParsedDocument(title, divide([b for b in blocks if b.text], sections))


def _body(lines: list[str], numbers: range, code_lines: set[int]) -> str:
    """The lines of a block, cleaned except for code."""
    parts: list[str] = []
    text: list[str] = []
    for n in numbers:
        if n in code_lines:
            if text:
                parts.append(_clean("\n".join(text)))
                text = []
            parts.append(lines[n])
        else:
            text.append(lines[n])
    if text:
        parts.append(_clean("\n".join(text)))
    return "\n".join(parts).strip("\n")


def _clean(text: str) -> str:
    """Without HTML and link targets. `code` is left alone."""
    parts = _CODE_SPAN.split(text)
    for i in range(0, len(parts), 2):
        part = _COMMENT.sub("", parts[i])
        part = _IMAGE.sub(r"\1", part)
        part = _LINK.sub(lambda m: f"{m[1]} ({m[2]})" if "://" in m[2] else m[1], part)
        part = _CELL.sub(lambda m: re.sub(r"\s+", " ", _LINE_END.sub(" ", m[0])), part)
        part = _LINE_END.sub("\n", _CELL_END.sub(" | ", part))
        parts[i] = _TAG.sub("", part)
    return re.sub(r"\n\s*\n+", "\n", "".join(parts)).strip()
