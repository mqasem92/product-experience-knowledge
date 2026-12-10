"""Compatibility metadata and integrity checks shared by the engine, `rag verify` and the bundle tooling.

Compatibility contract (all must hold for an engine to serve an index):
  * index meta `schema_version` == config.INDEX_SCHEMA_VERSION   (missing => "1", indexes built by v0.1)
  * index meta `model_fingerprint` == fingerprint of the local model file (query and passage vectors must
    come from the same model, otherwise semantic/hybrid results are silently wrong)
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path

from . import config

VECTOR_BYTES = 384 * 2  # float16[384]


class IncompatibleIndexError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


_fp_cache: dict[tuple, str] = {}


def model_fingerprint(model_dir: Path = config.MODEL_DIR) -> str:
    """First 16 hex chars of the model file's SHA-256 (cached per file identity)."""
    p = model_dir / config.MODEL_FILE
    try:
        st = p.stat()
    except FileNotFoundError:
        return "missing"
    key = (str(p), st.st_ino, st.st_size, st.st_mtime_ns)
    if key not in _fp_cache:
        _fp_cache[key] = sha256_file(p)[:16]
    return _fp_cache[key]


def file_identity(path: Path):
    try:
        st = os.stat(path)
        return (st.st_ino, st.st_size, st.st_mtime_ns)
    except FileNotFoundError:
        return None


def read_meta(con: sqlite3.Connection) -> dict:
    return {r[0]: r[1] for r in con.execute("SELECT key, value FROM meta")}


def read_meta_file(path: Path) -> dict:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return read_meta(con)
    finally:
        con.close()


def check_compatible(meta: dict, model_dir: Path = config.MODEL_DIR) -> None:
    """Raise IncompatibleIndexError with an actionable message if this engine must not serve the index."""
    schema = meta.get("schema_version", "1")
    if schema != config.INDEX_SCHEMA_VERSION:
        raise IncompatibleIndexError(
            f"index schema {schema} is not supported by this engine (expects {config.INDEX_SCHEMA_VERSION}). "
            "Install the runtime bundle that matches this index.")
    idx_fp, local_fp = meta.get("model_fingerprint"), model_fingerprint(model_dir)
    if local_fp == "missing":
        raise IncompatibleIndexError(f"embedding model not found in {model_dir}")
    if idx_fp != local_fp:
        raise IncompatibleIndexError(
            f"index was built with embedding model {idx_fp} but the local model is {local_fp}. "
            "Ship the matching models/ folder with this index (or rebuild the index).")


def index_summary(path: Path) -> dict:
    """Metadata + counts of an index file (read-only)."""
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        m = read_meta(con)
        q = lambda s: con.execute(s).fetchone()[0]  # noqa: E731
        return {
            "generation": int(m.get("generation", 0)),
            "updated_at": m.get("updated_at"),
            "schema_version": m.get("schema_version", "1"),
            "chunker_version": m.get("chunker_version"),
            "model_fingerprint": m.get("model_fingerprint"),
            "documents": q("SELECT count(*) FROM documents"),
            "pages": q("SELECT coalesce(sum(pages), 0) FROM documents"),
            "chunks": q("SELECT count(*) FROM chunks"),
        }
    finally:
        con.close()


def db_problems(path: Path, deep: bool = False) -> list[str]:
    """Structural checks. Read-only, except `deep` which runs the FTS integrity check and therefore needs a
    writable connection: only use deep=True on a throwaway copy, never on a live/shared index."""
    problems: list[str] = []
    try:
        con = sqlite3.connect(path) if deep else sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error as e:
        return [f"cannot open database: {e}"]
    try:
        r = con.execute("PRAGMA quick_check").fetchone()[0]
        if r != "ok":
            problems.append(f"sqlite quick_check: {r}")
        q = lambda s: con.execute(s).fetchone()[0]  # noqa: E731
        if q("SELECT count(*) FROM chunks") != q("SELECT count(*) FROM vectors"):
            problems.append("chunk/vector count mismatch")
        if q(f"SELECT count(*) FROM vectors WHERE length(v) != {VECTOR_BYTES}"):
            problems.append("vectors with wrong dimension")
        if q("SELECT count(*) FROM chunks WHERE doc_id NOT IN (SELECT id FROM documents)"):
            problems.append("orphan chunks")
        if q("SELECT count(*) FROM documents WHERE id NOT IN (SELECT doc_id FROM files)"):
            problems.append("documents without source file entry")
        if deep:
            con.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('integrity-check')")
    except sqlite3.Error as e:
        problems.append(f"database error: {e}")
    finally:
        con.close()
    return problems
