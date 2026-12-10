"""llms.txt (https://llmstxt.org): a Markdown list of a site's pages, made for AI. And llms-full.txt: all of them in one."""
from __future__ import annotations

import html
import re
from typing import Iterator

_HEADING = re.compile(r"^##\s+(.+?)\s*$")
_LINK = re.compile(r"\[((?:[^\[\]]|\[[^\]]*\])+)\]\(\s*<?([^)\s>]+)")
_FRONT_MATTER = re.compile(r"^---\n((?:[\w-]+:.*\n)+)---\n", re.MULTILINE)
_H1 = re.compile(r"^# (.+)$", re.MULTILINE)


def links(text: str) -> Iterator[tuple[str, str, str | None]]:
    """(title, address, the heading it is under)"""
    heading = None
    for line in text.splitlines():
        if m := _HEADING.match(line):
            heading = m[1]
        for m in _LINK.finditer(line):
            yield m[1].strip(), m[2], heading


def _same(title: str) -> str:
    """Titles are written a little differently in the two files: `code`, <code>, &amp;, \\-."""
    title = re.sub(r"</?(?:code|em|strong|b|i)>", "", title)
    return re.sub(r"[\s`*_\\]", "", html.unescape(title)).lower()


def split_pages(text: str, titles: list[str]) -> list[str] | None:
    """The pages of an llms-full.txt in which each starts with front matter. `titles`: those the llms.txt lists.

    None unless there are exactly these pages in this order: a wrong citation is worse than a missing page.
    """
    text = text.replace("\r\n", "\n")
    starts = list(_FRONT_MATTER.finditer(text))
    if starts:  # every page has the same first field; other blocks are examples inside a page
        first = starts[0][1].split(":")[0]
        starts = [m for m in starts if m[1].split(":")[0] == first]
    if len(starts) != len(titles):
        return None
    ends = [m.start() for m in starts[1:]] + [len(text)]
    pages = [text[m.end():end].strip() + "\n" for m, end in zip(starts, ends)]
    for page, title in zip(pages, titles):
        h1 = _H1.search(page)
        if not h1 or _same(h1[1]) != _same(title):
            return None
    return pages
