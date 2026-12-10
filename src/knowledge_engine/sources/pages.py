"""Documentation on the web: sources that are a list of pages. Every page becomes one Markdown or PDF document."""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urldefrag, urljoin, urlsplit

from ..errors import KnowledgeError
from . import llms_txt
from .base import Discovery, Item
from .html import to_markdown
from .web import Forbidden, Missing, Web, downloads_folder

_ANY_TEXT = "text/markdown, text/html;q=0.8, application/pdf;q=0.6, text/plain;q=0.5"
_MOST_LISTS = 1000
_POINTER = re.compile(r"^>.*(?:llms\.txt|complete documentation index).*\n?", re.MULTILINE | re.IGNORECASE)  # on every page, for AI


@dataclass(frozen=True)
class Page:
    address: str         # where it is downloaded
    location: str        # its address for people; also its identity
    title: str
    collection: str | None = None


@dataclass
class Guide:
    """Pages that are listed together."""
    pages: list[Page]                                  # those that are wanted
    listed: list[Page] = field(default_factory=list)   # all of them, in order
    bundle: str | None = None                          # address of one file with all that are listed, in the same order


@dataclass
class Survey:
    """What a source lists, before downloading it."""
    guides: list[Guide] = field(default_factory=list)
    excluded: int = 0     # links left out as requested. An excluded list counts as one
    outside: int = 0      # links to elsewhere
    complete: bool = True
    warnings: list[str] = field(default_factory=list)

    @property
    def pages(self) -> list[Page]:
        return [p for g in self.guides for p in g.pages]


class WebSource:
    """`source`: {"id", "type", "url", "exclude": [...], "max_pages": n}"""

    def __init__(self, source: dict, kb_folder: Path, progress: Callable[[str, int, int], None]):
        self.url, self.type = source["url"], source["type"]
        self.exclude = set(source.get("exclude", []))
        self.max_pages = source.get("max_pages")
        self.progress = progress
        self.web = Web(downloads_folder(kb_folder, source["id"]), self.url)

    # ------------------------------------------------------------ what is there
    def survey(self) -> Survey:
        """Reads only the lists of pages. Raises KnowledgeError if the first one cannot be read."""
        found = Survey()
        if self.web.robots(self.url).signals.get("ai-input") == "no":
            raise Forbidden(f"{urlsplit(self.url).netloc} says that its content is not to be used by AI assistants")
        if self.type == "web-page":
            found.guides.append(Guide([Page(self.url, _public(self.url), "")]))
        else:
            self._read_lists({"llms-txt": self._llms_txt, "sitemap": self._sitemap}[self.type], found)
        seen: set[str] = set()
        for guide in found.guides:
            guide.pages = [p for p in guide.pages if not (p.location in seen or seen.add(p.location))]
        return found

    def _wanted(self, url: str, found: Survey) -> bool:
        if not self.web.inside(url):
            found.outside += 1
        elif self.exclude & set(urlsplit(url).path.split("/")):
            found.excluded += 1
        else:
            return True
        return False

    def _read_lists(self, read: Callable, found: Survey) -> None:
        waiting: list[tuple[str, str | None]] = [(self.url, None)]
        done: set[str] = set()
        while waiting and len(done) < _MOST_LISTS:
            url, collection = waiting.pop(0)
            if url in done:
                continue
            done.add(url)
            self.progress("listing", len(done), len(done) + len(waiting))
            try:
                waiting += read(url, self.web.get(url).data.decode("utf-8", "replace"), collection, found)
            except KnowledgeError as e:
                if url == self.url:
                    raise
                found.complete = False
                found.warnings.append(str(e))
        if waiting:
            found.complete = False
            found.warnings.append(f"more than {_MOST_LISTS} lists of pages; the rest were not read")

    def _llms_txt(self, url: str, text: str, collection: str | None, found: Survey) -> list[tuple[str, str | None]]:
        """Adds the pages of an llms.txt. Returns the further ones that it lists."""
        if text.lstrip()[:1] == "<":
            raise KnowledgeError(f"{url} is a web page, not an llms.txt")
        guide, more = Guide([]), []
        for title, link, heading in llms_txt.links(text):
            link = urldefrag(urljoin(url, link))[0]
            name = urlsplit(link).path.rpartition("/")[2]
            if name == "llms-full.txt":
                if link == urljoin(url, "llms-full.txt"):
                    guide.bundle = link
                continue
            page = Page(link, _public(link), title, collection or heading)
            wanted = self._wanted(link, found)
            if name == "llms.txt":
                more += [(link, title)] if wanted else []
                continue
            guide.listed.append(page)
            if wanted:
                guide.pages.append(page)
        if guide.pages:
            found.guides.append(guide)
        return more

    def _sitemap(self, url: str, text: str, _: str | None, found: Survey) -> list[tuple[str, str | None]]:
        if text.lstrip()[:1] != "<":  # the protocol also allows plain text: one address per line
            lists, addresses = False, [line.strip() for line in text.splitlines() if "://" in line]
        else:
            try:
                root = ElementTree.fromstring(text.encode("utf-8"))
            except ElementTree.ParseError as e:
                raise KnowledgeError(f"{url} is not a readable sitemap: {e}") from e
            addresses = [(e.text or "").strip() for e in root.iter() if e.tag.rpartition("}")[2] == "loc"]
            lists = root.tag.rpartition("}")[2] == "sitemapindex"
        wanted = [a for a in addresses if self._wanted(a, found)]
        if lists:
            return [(a, None) for a in wanted]
        if wanted:
            found.guides.append(Guide([Page(a, _public(a), "", self._folder(a)) for a in wanted]))
        return []

    def _folder(self, url: str) -> str | None:
        parts = urlsplit(url)
        rest = f"{parts.netloc.lower()}{parts.path}"[len(self.web.boundary):]
        return rest.split("/")[0] if "/" in rest else None

    # ------------------------------------------------------------ its content
    def discover(self) -> Discovery:
        survey = self.survey()
        pages = len(survey.pages)
        if not pages:
            raise KnowledgeError(f"{self.url} lists no pages", "nothing was removed")
        if self.max_pages and pages > self.max_pages:
            raise KnowledgeError(f"{self.url} now lists {pages} pages; you approved up to {self.max_pages}",
                                 "to look at them and approve again: kb add <knowledge base> <the same address>")
        found = Discovery(complete=survey.complete, warnings=survey.warnings)
        done = 0
        for guide in survey.guides:
            contents = self._from_bundle(guide)
            for page in guide.pages:
                done += 1
                self.progress("downloading", done, pages)
                try:
                    if contents is not None:
                        found.items.append(_item(page, contents[page.location].encode("utf-8")))
                    else:
                        self._read_page(page, found)
                except Missing:
                    found.unsupported.append(f"{page.location} (listed, but does not exist)")
                except KnowledgeError as e:
                    found.complete = False
                    found.warnings.append(str(e))
        _shorten(found.warnings)
        self.web.finish(found.complete)
        return found

    def _from_bundle(self, guide: Guide) -> dict[str, str] | None:
        """None if there is no such file, or if it is not certain which text belongs to which page."""
        if not guide.bundle:
            return None
        try:
            text = self.web.get(guide.bundle).data.decode("utf-8", "replace")
        except KnowledgeError:
            return None
        texts = llms_txt.split_pages(text, [p.title for p in guide.listed])
        return None if texts is None else {p.location: _POINTER.sub("", t) for p, t in zip(guide.listed, texts)}

    def _read_page(self, page: Page, found: Discovery) -> None:
        d = self.web.get(page.address, _ANY_TEXT)
        if d.media_type == "application/pdf":
            found.items.append(_item(page, d.data, d.media_type))
            return
        if d.media_type in ("text/html", "application/xhtml+xml"):
            text = to_markdown(d.data.decode("utf-8", "replace"))
        elif d.media_type in ("text/markdown", "text/x-markdown", "text/plain"):
            text = _POINTER.sub("", d.data.decode("utf-8", "replace"))
        else:
            found.unsupported.append(f"{page.location} ({d.media_type})")
            return
        found.items.append(_item(page, text.encode("utf-8")))


def _item(page: Page, data: bytes, media_type: str = "text/markdown") -> Item:
    return Item(page.location, hashlib.sha256(data).hexdigest(), media_type, lambda: data, page.collection)


def _public(url: str) -> str:
    """The address for people of a page that is offered as Markdown: /guide/page.md -> /guide/page"""
    url = urldefrag(url)[0]
    for ending in (".md", ".mdx"):
        if url.endswith(ending):
            url = url.removesuffix(ending)
            return url.removesuffix("index") if url.endswith("/index") else url
    return url


def _shorten(warnings: list[str], most: int = 10) -> None:
    if len(warnings) > most:
        warnings[most:] = [f"... and {len(warnings) - most} more problems like these"]
