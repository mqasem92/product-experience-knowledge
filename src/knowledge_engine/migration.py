"""Converts an index of the proof of concept (schema 1) into a knowledge base. Nothing is parsed or embedded again: text,
vectors and order are copied, so search results stay the same. Removable once no schema 1 index is in use."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .errors import KnowledgeError
from .indexing import references, store
from .indexing.embedder import DIMENSION, MODEL_NAME
from .lifecycle.knowledge_base import KnowledgeBase
from .lifecycle.versions import Version


def convert(old_index: Path, kb: KnowledgeBase, source_id: str, number: int) -> Version:
    """Publish `old_index` as version `number` of `kb`. The old index is only read."""
    if kb.versions.current() is not None:
        raise KnowledgeError(f"{kb.id!r} already has an index; nothing was converted")
    source = next(s for s in kb.sources if s["id"] == source_id)
    old = store.open_readonly(old_index)
    try:
        old_meta = store.read_meta(old)
        if old_meta.get("schema_version", "1") != "1":
            raise KnowledgeError(f"{old_index} is not a schema 1 index")
        with kb.versions.candidate() as candidate:
            new = store.create(candidate / "index.sqlite")
            try:
                _copy(old, new, source)
                store.write_meta(new, schema_version=store.SCHEMA_VERSION, kb_id=kb.id, kb_uid=kb.uid, version=number,
                                 model_name=MODEL_NAME, model_fingerprint=old_meta["model_fingerprint"],
                                 vector_dimension=DIMENSION, synced_at=old_meta.get("updated_at", ""))
                new.commit()
                _verify(old, new)
                new.execute("INSERT INTO passages_fts(passages_fts) VALUES ('optimize')")
                new.commit()
                new.execute("VACUUM")
                counts = store.counts(new)
            finally:
                new.close()
            return kb.versions.publish(candidate, {
                "reason": f"converted from schema 1, generation {old_meta.get('generation')}", **counts}, number)
    finally:
        old.close()


def _copy(old: sqlite3.Connection, new: sqlite3.Connection, source: dict) -> None:
    new.execute("INSERT INTO sources(id, type, label, url) VALUES (?, ?, ?, NULL)",
                (source["id"], source["type"], source.get("label", source["id"])))
    for d in old.execute("SELECT * FROM documents ORDER BY id").fetchall():
        key = references.document_key(source["id"], d["path"])
        new.execute("INSERT INTO documents(id, key, source_id, title, name, media_type, pages, content_sha256, retrieved_at) "
                    "VALUES (?, ?, ?, ?, ?, 'application/pdf', ?, ?, ?)",
                    (d["id"], key, source["id"], d["title"], d["filename"], d["pages"], d["sha256"], d["indexed_at"]))
        new.executemany("INSERT INTO document_locations(document_id, location, collection, source_id) VALUES (?, ?, ?, ?)",
                        [(*r, source["id"]) for r in old.execute("SELECT doc_id, path, collection FROM files WHERE doc_id = ?", (d["id"],))])
        chunks = old.execute("SELECT * FROM chunks WHERE doc_id = ? ORDER BY ord", (d["id"],)).fetchall()
        for c, passage_key in zip(chunks, references.passage_keys(key, (c["text"] for c in chunks))):
            new.execute("INSERT INTO passages(id, key, document_id, ord, title, section, text, page_start, page_end) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (c["id"], passage_key, d["id"], c["ord"], c["title"], c["section"], c["text"],
                         c["page_start"], c["page_end"]))
            new.execute("INSERT INTO reference_aliases(alias, key) VALUES (?, ?)", (str(c["id"]), passage_key))
    new.executemany("INSERT INTO vectors(passage_id, v) VALUES (?, ?)",
                    [tuple(r) for r in old.execute("SELECT chunk_id, v FROM vectors ORDER BY chunk_id")])


def _verify(old: sqlite3.Connection, new: sqlite3.Connection) -> None:
    """Everything search depends on must be identical, or nothing is published."""
    pairs = {
        "passages": ("SELECT id, doc_id, ord, title, section, page_start, page_end, text FROM chunks ORDER BY id",
                     "SELECT id, document_id, ord, title, section, page_start, page_end, text FROM passages ORDER BY id"),
        "vectors": ("SELECT chunk_id, v FROM vectors ORDER BY chunk_id", "SELECT passage_id, v FROM vectors ORDER BY passage_id"),
        "documents": ("SELECT id, sha256, title, filename, pages FROM documents ORDER BY id",
                      "SELECT id, content_sha256, title, name, pages FROM documents ORDER BY id"),
        "locations": ("SELECT doc_id, path, collection FROM files ORDER BY path",
                      "SELECT document_id, location, collection FROM document_locations ORDER BY location"),
    }
    for name, (before, after) in pairs.items():
        if [tuple(r) for r in old.execute(before)] != [tuple(r) for r in new.execute(after)]:
            raise KnowledgeError(f"conversion check failed: {name} differ; nothing was published")
    if found := store.problems(new, deep=True):
        raise KnowledgeError("conversion check failed: " + "; ".join(found) + "; nothing was published")


def reference_map(index: Path) -> dict[str, str]:
    """{old passage number: new reference}, for projects that stored the old numbers."""
    con = store.open_readonly(index)
    try:
        kb_id = store.read_meta(con)["kb_id"]
        return {alias: f"{kb_id}:{key}" for alias, key in con.execute(
            "SELECT alias, key FROM reference_aliases ORDER BY CAST(alias AS INTEGER)")}
    finally:
        con.close()
