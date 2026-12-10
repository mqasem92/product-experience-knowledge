"""SQLite index (chunks + FTS5 + vectors) and incremental sync against the documents folder."""
from __future__ import annotations

import sqlite3
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import config, extract

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS documents(
    id INTEGER PRIMARY KEY,
    sha256 TEXT UNIQUE NOT NULL,
    title TEXT, filename TEXT, path TEXT, collection TEXT,
    pages INTEGER, n_chunks INTEGER, indexed_at TEXT);
CREATE TABLE IF NOT EXISTS files(          -- every physical file (duplicates map to the same document)
    path TEXT PRIMARY KEY, doc_id INTEGER NOT NULL, collection TEXT, sig TEXT);
CREATE TABLE IF NOT EXISTS chunks(
    id INTEGER PRIMARY KEY,
    doc_id INTEGER NOT NULL, ord INTEGER NOT NULL,
    title TEXT, section TEXT, page_start INTEGER, page_end INTEGER, text TEXT);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc_id, ord);
CREATE TABLE IF NOT EXISTS vectors(chunk_id INTEGER PRIMARY KEY, v BLOB NOT NULL);  -- float16[384]
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    title, section, text, content='chunks', content_rowid='id', tokenize="porter unicode61 tokenchars '_'");
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, title, section, text) VALUES (new.id, new.title, new.section, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, title, section, text)
    VALUES ('delete', old.id, old.title, old.section, old.text);
    DELETE FROM vectors WHERE chunk_id = old.id;
END;
"""


def connect(path: Path = config.INDEX_PATH, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        if not path.exists():
            raise FileNotFoundError(f"No index at {path}. Build it with `uv run rag index`.")
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(path)
        con.executescript(SCHEMA)
    con.row_factory = sqlite3.Row
    return con


def get_meta(con, key, default=None):
    r = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def set_meta(con, key, value):
    con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, str(value)))


@dataclass
class SyncReport:
    files_scanned: int = 0
    unique_docs: int = 0
    added_files: list[str] = field(default_factory=list)
    updated_files: list[str] = field(default_factory=list)
    deleted_files: list[str] = field(default_factory=list)
    duplicate_files: list[tuple[str, str]] = field(default_factory=list)  # (path, canonical path)
    docs_indexed: int = 0
    docs_removed: int = 0
    chunks_added: int = 0
    pages_indexed: int = 0
    seconds_parse: float = 0.0
    seconds_embed: float = 0.0
    seconds_total: float = 0.0
    full_rebuild_reason: str = ""

    def summary(self) -> str:
        lines = [
            f"files scanned: {self.files_scanned} -> unique documents: {self.unique_docs}",
            f"added files: {len(self.added_files)}  updated: {len(self.updated_files)}  "
            f"deleted: {len(self.deleted_files)}  duplicates (not re-indexed): {len(self.duplicate_files)}",
            f"documents (re)indexed: {self.docs_indexed} ({self.pages_indexed} pages, {self.chunks_added} chunks)  "
            f"documents removed: {self.docs_removed}",
            f"time: parse {self.seconds_parse:.1f}s  embed {self.seconds_embed:.1f}s  total {self.seconds_total:.1f}s",
        ]
        if self.full_rebuild_reason:
            lines.insert(0, f"FULL REBUILD: {self.full_rebuild_reason}")
        for tag, items in (("+", self.added_files), ("~", self.updated_files), ("-", self.deleted_files),
                           ("=", [f"{p}  (duplicate of {c})" for p, c in self.duplicate_files])):
            lines += [f"  {tag} {p}" for p in items[:15]]
            if len(items) > 15:
                lines.append(f"  {tag} ... and {len(items) - 15} more")
        return "\n".join(lines)


def _canonical(paths: list[str]) -> str:
    # prefer a loose file over a zip member, then shortest / alphabetical path
    return sorted(paths, key=lambda p: ("!/" in p, len(p), p))[0]


def sync(docs_dir: Path = config.DOCS_DIR, index_path: Path = config.INDEX_PATH, *,
         full: bool = False, allow_empty: bool = False, force: bool = False,
         log=lambda m: print(m, file=sys.stderr)) -> SyncReport:
    from .embed import Embedder, model_fingerprint

    t0 = time.perf_counter()
    rep = SyncReport()
    if not docs_dir.is_dir():
        raise FileNotFoundError(f"Documents folder not found: {docs_dir}")
    files = extract.scan(docs_dir)
    if not files and not allow_empty:
        raise RuntimeError(f"No PDFs found in {docs_dir}; refusing to empty the index (use --allow-empty).")
    rep.files_scanned = len(files)

    con = connect(index_path)
    fp = model_fingerprint()
    if get_meta(con, "model_fingerprint") not in (None, fp):
        rep.full_rebuild_reason = "embedding model changed"
    elif get_meta(con, "chunker_version") not in (None, config.CHUNKER_VERSION):
        rep.full_rebuild_reason = "chunker version changed"
    elif full:
        rep.full_rebuild_reason = "requested (--full)"
    if rep.full_rebuild_reason:  # drop + recreate so schema/tokenizer changes take effect
        for t in ("chunks_fts", "vectors", "chunks", "files", "documents"):
            con.execute(f"DROP TABLE IF EXISTS {t}")
        con.commit()
        con.executescript(SCHEMA)

    old_files = {r["path"]: r for r in con.execute(
        "SELECT f.path, f.sig, d.sha256 FROM files f JOIN documents d ON d.id = f.doc_id")}
    old_docs = {r["sha256"]: r["id"] for r in con.execute("SELECT id, sha256 FROM documents")}

    # 1. hash only files whose cheap signature changed
    sha_of: dict[str, str] = {}
    by_sha: dict[str, list[extract.SourceFile]] = {}
    for f in files:
        prev = old_files.get(f.rel_path)
        sha = prev["sha256"] if prev is not None and prev["sig"] == f.sig else extract.sha256(f.read())
        sha_of[f.rel_path] = sha
        by_sha.setdefault(sha, []).append(f)
        if prev is None:
            rep.added_files.append(f.rel_path)
        elif prev["sha256"] != sha:
            rep.updated_files.append(f.rel_path)
    rep.deleted_files = sorted(set(old_files) - set(sha_of))
    rep.unique_docs = len(by_sha)
    for sha, fs in by_sha.items():
        canon = _canonical([f.rel_path for f in fs])
        rep.duplicate_files += [(f.rel_path, canon) for f in fs if f.rel_path != canon]

    # guard: a partial local copy of the docs folder must not silently wipe the shared index
    gone = [sha for sha in old_docs if sha not in by_sha]
    if len(gone) > max(3, len(old_docs) // 2) and not force:
        con.close()
        raise RuntimeError(f"Sync would remove {len(gone)} of {len(old_docs)} indexed documents "
                           f"(is {docs_dir} incomplete?). Re-run with --force if this is intended.")

    # 2. remove documents whose content no longer exists anywhere
    for sha, doc_id in old_docs.items():
        if sha not in by_sha:
            con.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))  # trigger drops FTS rows + vectors
            con.execute("DELETE FROM documents WHERE id=?", (doc_id,))
            rep.docs_removed += 1
    con.commit()

    # 3. index new content
    new_shas = [s for s in by_sha if s not in old_docs]
    embedder = Embedder() if new_shas else None
    for n, sha in enumerate(new_shas, 1):
        fs = by_sha[sha]
        canon = next(f for f in fs if f.rel_path == _canonical([x.rel_path for x in fs]))
        filename = canon.rel_path.rsplit("/", 1)[-1]
        t = time.perf_counter()
        doc = extract.parse_pdf(canon.read(), filename)
        rep.seconds_parse += time.perf_counter() - t

        t = time.perf_counter()
        texts = [f"{doc.title}\n{c['section']}\n{c['text']}" for c in doc.chunks]
        vecs = embedder.embed_passages(texts) if texts else np.zeros((0, 384), np.float32)
        rep.seconds_embed += time.perf_counter() - t

        cur = con.execute(
            "INSERT INTO documents(sha256, title, filename, path, collection, pages, n_chunks, indexed_at) "
            "VALUES (?,?,?,?,?,?,?,datetime('now'))",
            (sha, doc.title, filename, canon.rel_path, canon.collection, doc.pages, len(doc.chunks)))
        doc_id = cur.lastrowid
        for i, (c, v) in enumerate(zip(doc.chunks, vecs)):
            cid = con.execute(
                "INSERT INTO chunks(doc_id, ord, title, section, page_start, page_end, text) VALUES (?,?,?,?,?,?,?)",
                (doc_id, i, doc.title, c["section"], c["page_start"], c["page_end"], c["text"])).lastrowid
            con.execute("INSERT INTO vectors(chunk_id, v) VALUES (?, ?)", (cid, v.astype(np.float16).tobytes()))
        con.commit()
        rep.docs_indexed += 1
        rep.pages_indexed += doc.pages
        rep.chunks_added += len(doc.chunks)
        log(f"[{n}/{len(new_shas)}] {filename}: {doc.pages} pages -> {len(doc.chunks)} chunks")

    # 4. rewrite the file map (cheap) and refresh canonical names for surviving documents
    con.execute("DELETE FROM files")
    doc_ids = {r["sha256"]: r["id"] for r in con.execute("SELECT id, sha256 FROM documents")}
    for f in files:
        con.execute("INSERT INTO files(path, doc_id, collection, sig) VALUES (?,?,?,?)",
                    (f.rel_path, doc_ids[sha_of[f.rel_path]], f.collection, f.sig))
    for sha, fs in by_sha.items():
        canon = next(f for f in fs if f.rel_path == _canonical([x.rel_path for x in fs]))
        con.execute("UPDATE documents SET path=?, filename=?, collection=? WHERE sha256=?",
                    (canon.rel_path, canon.rel_path.rsplit("/", 1)[-1], canon.collection, sha))

    changed = rep.docs_indexed or rep.docs_removed or rep.added_files or rep.deleted_files or rep.updated_files
    set_meta(con, "model_name", config.MODEL_NAME)
    set_meta(con, "model_fingerprint", fp)
    set_meta(con, "chunker_version", config.CHUNKER_VERSION)
    set_meta(con, "schema_version", config.INDEX_SCHEMA_VERSION)
    if changed:
        set_meta(con, "generation", int(get_meta(con, "generation", 0)) + 1)
        set_meta(con, "updated_at", time.strftime("%Y-%m-%dT%H:%M:%S"))
    con.commit()
    if rep.docs_indexed or rep.docs_removed:
        con.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('optimize')")
        con.commit()
        con.execute("VACUUM")  # keep the shareable file compact
    con.close()
    rep.seconds_total = time.perf_counter() - t0
    return rep
