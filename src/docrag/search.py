"""Keyword (FTS5/BM25), semantic (dense cosine) and hybrid (RRF) retrieval + token-lean formatting."""
from __future__ import annotations

import math
import re
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import config
from .compat import check_compatible, file_identity, read_meta
from .index import connect, get_meta

MODES = ("hybrid", "keyword", "semantic")
RRF_K = 60
CANDIDATES = 50

_STOP = set("""a an and are as at be by can could do does for from how i if in into is it its me my of on or
our should so than that the their then there these this to was we what when where which who why will with
would you your""".split())
_TOKEN = re.compile(r"[A-Za-z0-9_]+")


def fts_query(q: str) -> str:
    """OR-query of non-stopword terms. Identifiers with '_' are kept whole (indexed as one token) + split."""
    toks: list[str] = []
    for t in _TOKEN.findall(q.lower()):
        t = t.strip("_")
        if not t:
            continue
        toks.append(t)
        if "_" in t:
            toks += [p for p in t.split("_") if p]
    keep = [t for t in toks if t not in _STOP] or toks
    return " OR ".join(f'"{t}"' for t in dict.fromkeys(keep))


_IDENT = re.compile(r"_|[A-Za-z0-9][:/.][A-Za-z0-9]|[a-z][A-Z]|[A-Za-z]\d|\d[A-Za-z]|[A-Z]{2,}-\d")


def has_identifier(q: str) -> bool:
    """snake_case, ns:Action, /api/v2/x, file.xml, camelCase, ec2, CDMP-30936 -> True; plain prose -> False."""
    return any(_IDENT.search(tok.strip("?,;()'\"")) for tok in q.split())


def est_tokens(s: str) -> int:
    return math.ceil(len(s) / config.CHARS_PER_TOKEN)


@dataclass
class Hit:
    chunk_id: int
    score: float
    doc_id: int = 0
    filename: str = ""
    title: str = ""
    section: str = ""
    page_start: int = 0
    page_end: int = 0
    text: str = ""

    @property
    def pages(self) -> str:
        return f"p.{self.page_start}" if self.page_start == self.page_end else f"p.{self.page_start}-{self.page_end}"


class Engine:
    """Thread-safe, read-only. Loads vectors once and reloads automatically when the index changes:
    in place (`rag index` bumps meta.generation) or by file replacement (`rag apply-update`, atomic rename).
    Refuses to serve an index that is incompatible with the local engine/model (see compat.py)."""

    def __init__(self, index_path: Path = config.INDEX_PATH):
        self.index_path = index_path
        self._lock = threading.Lock()
        self._embedder = None
        self._failed_ident = None
        self._load(self._read_state())

    # ------------------------------------------------------------------ loading
    def _read_state(self) -> dict:
        ident = file_identity(self.index_path)
        con = connect(self.index_path, readonly=True)
        try:
            meta = read_meta(con)
            check_compatible(meta)  # L1: never mix vectors of different models / unknown schemas
            rows = con.execute("SELECT v.chunk_id, v.v, c.doc_id FROM vectors v JOIN chunks c ON c.id=v.chunk_id "
                               "ORDER BY v.chunk_id").fetchall()
        except Exception:
            con.close()
            raise
        return {
            "con": con, "ident": ident, "gen": meta.get("generation"), "meta": meta,
            "ids": np.array([r[0] for r in rows], dtype=np.int64),
            "vec_doc": np.array([r[2] for r in rows], dtype=np.int64),
            "mat": (np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float16).reshape(len(rows), -1)
                    .astype(np.float32)) if rows else np.zeros((0, 384), np.float32),
        }

    def _load(self, st: dict):
        old = getattr(self, "con", None)
        self.con, self._ident, self._gen, self.meta = st["con"], st["ident"], st["gen"], st["meta"]
        self.ids, self.vec_doc, self.mat = st["ids"], st["vec_doc"], st["mat"]
        if old is not None:
            old.close()

    def _check_reload(self):
        ident = file_identity(self.index_path)
        if ident is None:
            return  # file briefly missing / unreadable: keep serving what is loaded
        if ident == self._ident:
            try:  # same file: an in-place sync is visible through the open connection
                if get_meta(self.con, "generation") == self._gen:
                    return
            except Exception:
                return
        elif ident == self._failed_ident:
            return  # already tried this file and rejected it
        try:
            self._load(self._read_state())
            self._failed_ident = None
            print(f"docrag: index reloaded (generation {self._gen})", file=sys.stderr)
        except Exception as e:  # keep serving the previous, known-good index
            self._failed_ident = ident
            print(f"docrag: new index rejected, still serving generation {self._gen}: {e}", file=sys.stderr)

    @property
    def embedder(self):
        if self._embedder is None:
            from .embed import Embedder
            self._embedder = Embedder()
        return self._embedder

    def warmup(self):
        self.embedder.embed_query("warmup")

    # ------------------------------------------------------------------ filters
    def doc_ids_for(self, collection: str | None, document: str | None) -> set[int] | None:
        if not collection and not document:
            return None
        sql, args = "SELECT DISTINCT f.doc_id FROM files f JOIN documents d ON d.id=f.doc_id WHERE 1=1", []
        if collection:
            sql += " AND lower(f.collection) LIKE ?"
            args.append(f"%{collection.lower()}%")
        if document:
            sql += " AND (lower(f.path) LIKE ? OR lower(d.title) LIKE ?)"
            args += [f"%{document.lower()}%"] * 2
        return {r[0] for r in self.con.execute(sql, args)}

    # ------------------------------------------------------------------ retrievers
    def keyword(self, q: str, k: int, docs: set[int] | None = None) -> list[tuple[int, float]]:
        mq = fts_query(q)
        if not mq:
            return []
        sql = ("SELECT c.id, bm25(chunks_fts, 1.0, 2.0, 1.0) AS s FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid "
               "WHERE chunks_fts MATCH ?")
        args: list = [mq]
        if docs is not None:
            sql += f" AND c.doc_id IN ({','.join('?' * len(docs))})"
            args += list(docs)
        sql += " ORDER BY s LIMIT ?"
        args.append(k)
        return [(r[0], -r[1]) for r in self.con.execute(sql, args)]

    def semantic(self, q: str, k: int, docs: set[int] | None = None) -> list[tuple[int, float]]:
        if not len(self.ids):
            return []
        sims = self.mat @ self.embedder.embed_query(q)
        if docs is not None:
            sims = np.where(np.isin(self.vec_doc, list(docs)), sims, -np.inf)
        k = min(k, len(sims))
        top = np.argpartition(-sims, k - 1)[:k]
        top = top[np.argsort(-sims[top])]
        return [(int(self.ids[i]), float(sims[i])) for i in top if np.isfinite(sims[i])]

    def hybrid(self, q: str, k: int, docs: set[int] | None = None) -> list[tuple[int, float]]:
        """Reciprocal Rank Fusion. Exact identifiers (codes, property names, API paths) are something dense
        embeddings handle poorly, so the keyword list gets double weight when the query contains one."""
        kw_w = 2.0 if has_identifier(q) else 1.0
        fused: dict[int, float] = {}
        for w, res in ((kw_w, self.keyword(q, CANDIDATES, docs)), (1.0, self.semantic(q, CANDIDATES, docs))):
            for rank, (cid, _) in enumerate(res):
                fused[cid] = fused.get(cid, 0.0) + w / (RRF_K + rank + 1)
        return sorted(fused.items(), key=lambda x: -x[1])[:k]

    # ------------------------------------------------------------------ public API
    def search(self, q: str, k: int = 5, mode: str = "hybrid",
               collection: str | None = None, document: str | None = None) -> list[Hit]:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        with self._lock:
            self._check_reload()
            docs = self.doc_ids_for(collection, document)
            if docs is not None and not docs:
                return []
            ranked = getattr(self, mode)(q, k, docs)
            return self.fetch(ranked)

    def fetch(self, ranked: list[tuple[int, float]]) -> list[Hit]:
        if not ranked:
            return []
        ids = [cid for cid, _ in ranked]
        rows = {r["id"]: r for r in self.con.execute(
            "SELECT c.id, c.doc_id, d.filename, c.title, c.section, c.page_start, c.page_end, c.text "
            f"FROM chunks c JOIN documents d ON d.id=c.doc_id WHERE c.id IN ({','.join('?' * len(ids))})", ids)}
        return [Hit(cid, s, r["doc_id"], r["filename"], r["title"], r["section"], r["page_start"], r["page_end"], r["text"])
                for cid, s in ranked if (r := rows.get(cid))]

    def read(self, chunk_id: int, neighbors: int = 1) -> list[Hit]:
        with self._lock:
            self._check_reload()
            r = self.con.execute("SELECT doc_id, ord FROM chunks WHERE id=?", (chunk_id,)).fetchone()
            if not r:
                return []
            ids = [x[0] for x in self.con.execute(
                "SELECT id FROM chunks WHERE doc_id=? AND ord BETWEEN ? AND ? ORDER BY ord",
                (r["doc_id"], r["ord"] - neighbors, r["ord"] + neighbors))]
            return self.fetch([(i, 0.0) for i in ids])

    def documents(self, collection: str | None = None) -> list[dict]:
        sql = ("SELECT d.id, d.filename, d.title, d.pages, d.n_chunks, group_concat(f.path, ' | ') AS paths "
               "FROM documents d JOIN files f ON f.doc_id = d.id")
        args = []
        if collection:
            sql += " WHERE lower(f.collection) LIKE ?"
            args.append(f"%{collection.lower()}%")
        sql += " GROUP BY d.id ORDER BY d.path"
        return [dict(r) for r in self.con.execute(sql, args)]


# ---------------------------------------------------------------------- formatting
def format_hits(hits: list[Hit], max_tokens: int = 2500, header: bool = True) -> str:
    """Compact, citation-first plain text (cheaper than JSON). Truncates to stay under max_tokens."""
    if not hits:
        return "No matching passages found."
    out, used = [], 0
    for i, h in enumerate(hits, 1):
        head = f"[{i}] {h.filename} {h.pages} | {h.section} | id={h.chunk_id}" if header else ""
        body = h.text
        cost = est_tokens(head) + est_tokens(body) + 1
        if used + cost > max_tokens:
            room = int((max_tokens - used - est_tokens(head) - 1) * config.CHARS_PER_TOKEN)
            if room < 200:
                out.append(f"(+{len(hits) - i + 1} more results omitted to respect max_tokens={max_tokens})")
                break
            body = body[:room].rsplit(" ", 1)[0] + " …"
            cost = est_tokens(head) + est_tokens(body) + 1
        out.append(f"{head}\n{body}" if head else body)
        used += cost
    return "\n\n".join(out)


def timed_search(engine: Engine, q: str, **kw) -> tuple[list[Hit], float]:
    t = time.perf_counter()
    hits = engine.search(q, **kw)
    return hits, (time.perf_counter() - t) * 1000
