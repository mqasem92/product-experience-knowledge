"""Web pages as Markdown: the main content only, without menus and scripts."""
from __future__ import annotations

import re
from html.parser import HTMLParser

_SKIP = {"script", "style", "nav", "header", "footer", "aside", "form", "button", "svg", "noscript", "template", "iframe",
         "head", "dialog", "select"}
_SKIP_ROLES = {"navigation", "banner", "contentinfo", "search", "complementary", "dialog"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_BLOCKS = {"p", "div", "section", "article", "main", "ul", "ol", "dl", "dt", "dd", "table", "blockquote", "figure",
           "figcaption", "details", "summary", "h1", "h2", "h3", "h4", "h5", "h6"}


class _Reader(HTMLParser):
    def __init__(self, root: str | None):
        super().__init__(convert_charrefs=True)
        self.root, self.title = root, ""
        self.parts: list[str] = []
        self.inside = 0 if root else 1          # how deep inside the main content
        self.open: list[tuple[str, bool]] = []  # (element, whether it starts something to skip)
        self.skipping = self.pre = 0
        self.cells: list[str] | None = None     # of the table row being read
        self.in_title = False

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag == "title":
            self.in_title = not self.title
        if tag in _VOID:
            if tag == "br":
                self._add("\n" if self.pre else " ")
            return
        skip = (tag in _SKIP or attributes.get("role") in _SKIP_ROLES or "hidden" in attributes
                or attributes.get("aria-hidden") == "true")
        self.open.append((tag, skip))
        self.skipping += skip
        self.inside += tag == self.root
        if tag == "pre":
            self._add("\n\n```\n")
            self.pre += 1
        elif self.cells is not None:
            if tag in ("td", "th"):
                self.cells.append("")
            elif tag in _BLOCKS or tag == "li":
                self._add(" ")
        elif tag == "tr":
            self.cells = []
        elif re.fullmatch("h[1-6]", tag):
            self._add(f"\n\n{'#' * int(tag[1])} ")
        elif tag == "li":
            self._add("\n- ")
        elif tag == "code" and not self.pre:
            self._add("`")
        elif tag in _BLOCKS:
            self._add("\n\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag not in [name for name, _ in self.open]:
            return
        while self.open:  # also closes what the page forgot to close
            name, skip = self.open.pop()
            if name == "pre" and self.pre:
                self.pre -= 1
                self._add("\n```\n\n")
            elif name == "tr" and self.cells is not None:
                cells, self.cells = [re.sub(r"\s+", " ", c).strip() for c in self.cells], None
                if any(cells):
                    self._add("\n" + " | ".join(cells))
            elif name == "code" and not self.pre:
                self._add("`" if self.cells is None or self.cells else "")
            elif name in _BLOCKS and self.cells is None:
                self._add("\n\n")
            self.skipping -= skip
            self.inside -= name == self.root
            if name == tag:
                break

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        self._add(data if self.pre else re.sub(r"\s+", " ", data))

    def _add(self, text: str) -> None:
        if not self.inside or self.skipping:
            return
        if self.cells:
            self.cells[-1] += text
        elif self.cells is None:
            self.parts.append(text)


def to_markdown(page: str) -> str:
    text = title = ""
    for root in ("main", "article", "body", None):
        if root is None or re.search(rf"<{root}[\s>]", page, re.IGNORECASE):
            reader = _Reader(root)
            reader.feed(page)
            reader.close()
            text, title = _tidy("".join(reader.parts)), " ".join(reader.title.split())
            if len(text) > 200:
                break
    if (heading := re.search(r"^# ", text, re.MULTILINE)) and heading.start() < len(text) // 4:
        text = text[heading.start():]  # what is above the title is where one is on the site, not content
    if title and not re.search(r"^# ", text, re.MULTILINE):
        text = f"# {title}\n\n{text}"
    return text


def _tidy(text: str) -> str:
    parts = re.split(r"(```\n.*?\n```)", text, flags=re.DOTALL)
    for i in range(0, len(parts), 2):
        lines = (re.sub(r" +", " ", line).strip() for line in parts[i].split("\n"))
        part = re.sub(r"^-\n+(?![-#])(?=.)", "- ", "\n".join(lines), flags=re.MULTILINE)
        parts[i] = re.sub(r"\n{3,}", "\n\n", part)
    return "".join(parts).strip() + "\n"
