"""All installed knowledge bases: choosing which to search, and searching several at once."""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from pathlib import Path

from .. import settings
from ..errors import KnowledgeError
from ..indexing import references
from ..indexing.embedder import Embedder
from ..lifecycle import knowledge_base
from ..lifecycle.knowledge_base import KnowledgeBase
from .search import Found, Passage, Searcher

MAX_SEARCHED = 4


class ChoiceNeeded(KnowledgeError):
    """It is not clear which knowledge base is meant. Nothing was searched."""


@dataclass
class Result:
    """What one knowledge base answered."""
    id: str
    title: str
    found: Found | None = None
    error: str = ""


class Library:
    """Looks at the disk on every call, so new knowledge bases and new versions are there at once."""

    def __init__(self, embedder: Embedder | None = None, home: Path | None = None):
        self.embedder = embedder or Embedder()
        self._home = home
        self._searchers: dict[str, Searcher] = {}
        self._lock = threading.Lock()

    @property
    def home(self) -> Path:
        return self._home or settings.home()

    def ids(self) -> list[str]:
        return knowledge_base.ids(self.home)

    def all(self) -> list[KnowledgeBase]:
        """Those that can be read. A damaged one does not hide the others."""
        loaded = []
        for kb_id in self.ids():
            try:
                loaded.append(KnowledgeBase.load(self.home / kb_id))
            except KnowledgeError:
                pass
        return loaded

    def close(self) -> None:
        for searcher in self._searchers.values():
            searcher.close()
        self._searchers.clear()

    # ------------------------------------------------------------ choosing
    def choose(self, question: str, requested: list[str] = ()) -> list[KnowledgeBase]:
        """Those requested; else the only one; else those the question names. Never a guess."""
        everything = self.all()
        if requested:
            chosen = list(dict.fromkeys(self._named(name, everything) for name in requested))
        elif len(everything) == 1 and len(self.ids()) == 1:
            chosen = [everything[0].id]
        else:
            chosen = [kb.id for kb in everything if _mentions(question, kb)]
        if not self.ids():
            raise KnowledgeError(f"there are no knowledge bases in {self.home}")
        if not chosen:
            raise ChoiceNeeded("which knowledge base? Nothing was searched.",
                               "name one or more of: " + "; ".join(_introduce(kb) for kb in everything))
        if len(chosen) > MAX_SEARCHED:
            raise ChoiceNeeded(f"that is {len(chosen)} knowledge bases; at most {MAX_SEARCHED} can be searched at once",
                               f"choose from: {', '.join(chosen)}")
        return [KnowledgeBase.load(self.home / kb_id) for kb_id in chosen]

    def _named(self, name: str, everything: list[KnowledgeBase]) -> str:
        if name in self.ids():
            return name
        wanted = name.strip().casefold()
        matches = [kb.id for kb in everything if wanted in {n.casefold() for n in _names(kb)}]
        if len(matches) != 1:
            problem = f"there is no knowledge base {name!r}" if not matches else f"{name!r} can mean: {', '.join(matches)}"
            raise ChoiceNeeded(problem, f"available: {', '.join(self.ids()) or 'none'}")
        return matches[0]

    # ------------------------------------------------------------ searching
    def _searcher(self, kb: KnowledgeBase) -> Searcher:
        with self._lock:
            searcher = self._searchers.get(kb.id)
            if searcher and searcher.kb.uid != kb.uid:  # replaced by another with the same name
                searcher.close()
                searcher = None
            if searcher is None:
                searcher = self._searchers[kb.id] = Searcher(kb, self.embedder)
            searcher.kb = kb  # its settings may have changed
            return searcher

    def search(self, knowledge_bases: list[KnowledgeBase], question: str, **options) -> list[Result]:
        """Each is searched by itself: scores of different products cannot be compared. If one fails, the rest go on."""
        results = []
        for kb in knowledge_bases:
            try:
                results.append(Result(kb.id, kb.title, self._searcher(kb).find(question, **options)))
            except KnowledgeError as e:
                if len(knowledge_bases) == 1:
                    raise
                results.append(Result(kb.id, kb.title, error=str(e)))
        return results

    def read(self, reference: str, neighbors: int = 0) -> list[Passage]:
        kb_id, local = references.split(reference)
        if not local:  # an old reference: only a number
            if len(self.ids()) != 1 or not kb_id.isdigit():
                raise KnowledgeError(f"{reference!r} is not a complete passage reference",
                                     "copy one from search results, after 'ref='" if not kb_id.isdigit() else
                                     f"put the knowledge base before it, for example {self.ids()[0] if self.ids() else 'name'}:{kb_id}")
            kb_id, local = self.ids()[0], kb_id
        return self._searcher(knowledge_base.get(kb_id, self.home)).read(local, neighbors)


def _names(kb: KnowledgeBase) -> list[str]:
    return [kb.id, kb.title, *kb.aliases]


def _mentions(question: str, kb: KnowledgeBase) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", question, re.IGNORECASE) for name in _names(kb) if name)


def _introduce(kb: KnowledgeBase) -> str:
    return f"{kb.id} ({kb.description or kb.title})"
