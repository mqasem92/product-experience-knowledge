"""Searching one knowledge base: by keyword (BM25), by meaning (vectors), or both combined (the default)."""
from __future__ import annotations

import re
import sys
import threading
from dataclasses import dataclass

import numpy as np

from ..errors import KnowledgeError
from ..indexing import references, store
from ..indexing.embedder import Embedder
from ..lifecycle.knowledge_base import KnowledgeBase
from ..lifecycle.versions import Version

MODES = ("hybrid", "keyword", "semantic")
_FUSION_K = 60      # standard constant of reciprocal rank fusion
_CANDIDATES = 50    # results taken from each method before combining

_STOP_WORDS = frozenset("""a an and are as at be by can could do does for from how i if in into is it its me my of on
or our should so than that the their then there these this to was we what when where which who why will with would you
your""".split())
_WORD = re.compile(r"[A-Za-z0-9_]+")
# snake_case, ns:Action, /api/v2/x, file.xml, camelCase, ec2, ABC-123
_IDENTIFIER = re.compile(r"_|[A-Za-z0-9][:/.][A-Za-z0-9]|[a-z][A-Z]|[A-Za-z]\d|\d[A-Za-z]|[A-Z]{2,}-\d")


def keyword_query(question: str) -> str:
    """Any-word match, without common words. Names containing '_' are searched whole and by their parts."""
    words: list[str] = []
    for word in _WORD.findall(question.lower()):
        word = word.strip("_")
        if word:
            words.append(word)
            if "_" in word:
                words += [part for part in word.split("_") if part]
    kept = [w for w in words if w not in _STOP_WORDS] or words
    return " OR ".join(f'"{w}"' for w in dict.fromkeys(kept))


def _identifiers(question: str) -> list[str]:
    words = (word.strip("?,;()'\"") for word in question.split())
    return [word for word in words if _IDENTIFIER.search(word)]


def has_identifier(question: str) -> bool:
    return bool(_identifiers(question))


def _names_found(question: str, passages: list[Passage]) -> bool:
    """An exact name in the question is in the text: relevant, although vectors make little of such names."""
    return any(name.lower() in p.text.lower() for name in _identifiers(question) for p in passages)


@dataclass(frozen=True)
class Passage:
    reference: str
    title: str
    document: str
    url: str | None
    section: str
    page_start: int | None
    page_end: int | None
    anchor: str | None
    text: str
    score: float = 0.0

    @property
    def citation(self) -> str:
        """'guide.pdf p.3-4', or a page's URL."""
        if self.url:
            return f"{self.url}#{self.anchor}" if self.anchor else self.url
        if self.page_start is None:
            return self.document
        pages = f"{self.page_start}" if self.page_start == self.page_end else f"{self.page_start}-{self.page_end}"
        return f"{self.document} p.{pages}"


@dataclass(frozen=True)
class Found:
    """What a search found, and in which version."""
    passages: list[Passage]
    version: int
    low_relevance: bool = False  # probably not about what was asked


class _Index:
    """One open index version."""

    def __init__(self, kb: KnowledgeBase, version: Version):
        self.version = version
        self.con = store.open_readonly(version.index)
        try:
            self.meta = store.read_meta(self.con)
            store.check_identity(self.meta, kb.id, kb.uid)
            self._vectors = None
        except BaseException:
            self.con.close()
            raise

    @property
    def vectors(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(passage ids, their document ids, matrix). Loaded on the first semantic search."""
        if self._vectors is None:
            rows = self.con.execute("SELECT v.passage_id, p.document_id, v.v FROM vectors v "
                                    "JOIN passages p ON p.id = v.passage_id ORDER BY v.passage_id").fetchall()
            matrix = np.frombuffer(b"".join(r[2] for r in rows), dtype=np.float16).astype(np.float32)
            self._vectors = (np.array([r[0] for r in rows], dtype=np.int64),
                             np.array([r[1] for r in rows], dtype=np.int64),
                             matrix.reshape(len(rows), int(self.meta["vector_dimension"])))
        return self._vectors


class Searcher:
    """Searches the live version of a knowledge base, following it when another version goes live."""

    def __init__(self, kb: KnowledgeBase, embedder: Embedder | None = None, version: Version | None = None):
        """`version`: search only this one, live or not."""
        self.kb = kb
        self._pinned = version
        self._embedder = embedder or Embedder()
        self._lock = threading.Lock()
        self._rejected: int | None = None
        self._index = _Index(kb, self._live())

    def _live(self) -> Version:
        version = self._pinned or self.kb.versions.current()
        if version is None:
            raise KnowledgeError(f"{self.kb.id!r} has no index yet")
        return version

    def _follow(self) -> None:
        """Move to the live version. If it cannot be used, keep serving the one that works."""
        try:
            version = self._live()
            if version.number in (self._index.version.number, self._rejected):
                return
        except (KnowledgeError, OSError):
            return
        try:
            index = _Index(self.kb, version)
        except (KnowledgeError, OSError) as e:
            self._rejected = version.number
            print(f"{self.kb.id}: version {version.number} cannot be used, staying on "
                  f"{self._index.version.number}: {e}", file=sys.stderr)
            return
        old, self._index, self._rejected = self._index, index, None
        old.con.close()

    def close(self) -> None:
        self._index.con.close()

    @property
    def version(self) -> int:
        return self._index.version.number

    # ------------------------------------------------------------ public
    def search(self, question: str, k: int = 5, mode: str = "hybrid", collection: str | None = None,
               document: str | None = None) -> list[Passage]:
        return self.find(question, k, mode, collection, document).passages

    def find(self, question: str, k: int = 5, mode: str = "hybrid", collection: str | None = None,
             document: str | None = None) -> Found:
        if mode not in MODES:
            raise KnowledgeError(f"unknown search mode {mode!r}", f"use one of: {', '.join(MODES)}")
        if k < 1:
            raise KnowledgeError("the number of results must be at least 1")
        with self._lock:
            self._follow()
            documents = self._filter(collection, document)
            if documents is not None and not documents:
                return Found([], self.version)
            if mode == "keyword":
                return Found(self._fetch(self._keyword(question, k, documents)), self.version)
            similar = self._semantic(question, _CANDIDATES if mode == "hybrid" else k, documents)
            passages = self._fetch(self._fuse(question, k, documents, similar) if mode == "hybrid" else similar)
            low = bool(similar) and similar[0][1] < self.kb.relevance_cutoff and not _names_found(question, passages)
            return Found(passages, self.version, low)

    def read(self, local: str, neighbors: int = 0) -> list[Passage]:
        """A passage by the part of its reference after ':', with the passages around it."""
        with self._lock:
            self._follow()
            con = self._index.con
            find = "SELECT document_id, ord FROM passages WHERE key = ?"
            key, row = local, con.execute(find, (local,)).fetchone()
            if row is None and (alias := con.execute("SELECT key FROM reference_aliases WHERE alias = ?", (local,)).fetchone()):
                key = alias[0]
                row = con.execute(find, (key,)).fetchone()
            if row is None:
                raise self._not_found(local, key)
            ids = con.execute("SELECT id FROM passages WHERE document_id = ? AND ord BETWEEN ? AND ? ORDER BY ord",
                              (row["document_id"], row["ord"] - neighbors, row["ord"] + neighbors)).fetchall()
            return self._fetch([(r[0], 0.0) for r in ids])

    def _not_found(self, local: str, key: str) -> KnowledgeError:
        document = references.document_of(key)
        row = self._index.con.execute(
            "SELECT name, title FROM documents WHERE key IN (?, (SELECT key FROM reference_aliases WHERE alias = ?))",
            (document, document)).fetchone()  # the document, or its next edition
        if row:
            return KnowledgeError(f"the passage {self.kb.id}:{local} has changed since it was referenced",
                                  f"its document is now: {row['name']} ({row['title']})")
        return KnowledgeError(f"there is no passage {self.kb.id}:{local}")

    # ------------------------------------------------------------ methods: [(passage id, score)], best first
    def _filter(self, collection: str | None, document: str | None) -> set[int] | None:
        if not collection and not document:
            return None
        sql = "SELECT d.id FROM documents d JOIN document_locations l ON l.document_id = d.id WHERE 1 = 1"
        args: list[str] = []
        if collection:
            sql += " AND instr(lower(l.collection), ?) > 0"
            args.append(collection.lower())
        if document:
            sql += " AND (instr(lower(l.location), ?) > 0 OR instr(lower(d.title), ?) > 0)"
            args += [document.lower()] * 2
        return {r[0] for r in self._index.con.execute(sql, args)}

    def _keyword(self, question: str, k: int, documents: set[int] | None) -> list[tuple[int, float]]:
        query = keyword_query(question)
        if not query:
            return []
        sql = ("SELECT p.id, bm25(passages_fts, 1.0, 2.0, 1.0) AS s FROM passages_fts "  # section titles count double
               "JOIN passages p ON p.id = passages_fts.rowid WHERE passages_fts MATCH ?")
        args: list = [query]
        if documents is not None:
            sql += f" AND p.document_id IN ({','.join('?' * len(documents))})"
            args += list(documents)
        rows = self._index.con.execute(sql + " ORDER BY s LIMIT ?", [*args, k])
        return [(r[0], -r[1]) for r in rows]

    def _semantic(self, question: str, k: int, documents: set[int] | None) -> list[tuple[int, float]]:
        store.check_model(self._index.meta, self._embedder.fingerprint)
        ids, document_ids, matrix = self._index.vectors
        if not len(ids):
            return []
        similarity = matrix @ self._embedder.embed_question(question)
        if documents is not None:
            similarity = np.where(np.isin(document_ids, list(documents)), similarity, -np.inf)
        k = min(k, len(ids))
        top = np.argpartition(-similarity, k - 1)[:k]
        top = top[np.argsort(-similarity[top])]
        return [(int(ids[i]), float(similarity[i])) for i in top if np.isfinite(similarity[i])]

    def _fuse(self, question: str, k: int, documents: set[int] | None,
              similar: list[tuple[int, float]]) -> list[tuple[int, float]]:
        """Reciprocal rank fusion. Keyword rank counts double for exact names, which vectors handle poorly."""
        keyword_weight = 2.0 if has_identifier(question) else 1.0
        fused: dict[int, float] = {}
        for weight, results in ((keyword_weight, self._keyword(question, _CANDIDATES, documents)),
                                (1.0, similar)):
            for rank, (passage_id, _) in enumerate(results):
                fused[passage_id] = fused.get(passage_id, 0.0) + weight / (_FUSION_K + rank + 1)
        return sorted(fused.items(), key=lambda item: -item[1])[:k]

    def _fetch(self, ranked: list[tuple[int, float]]) -> list[Passage]:
        ids = [i for i, _ in ranked]
        rows = {r["id"]: r for r in self._index.con.execute(
            "SELECT p.*, d.name, d.url FROM passages p JOIN documents d ON d.id = p.document_id "
            f"WHERE p.id IN ({','.join('?' * len(ids))})", ids)}
        return [Passage(f"{self.kb.id}:{r['key']}", r["title"], r["name"], r["url"], r["section"], r["page_start"],
                        r["page_end"], r["anchor"], r["text"], score)
                for i, score in ranked if (r := rows.get(i))]
