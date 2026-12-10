"""The index file: schema 2. See docs/ARCHITECTURE.md for what each table holds."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from ..errors import KnowledgeError

SCHEMA_VERSION = "2"

# Changing anything a reader depends on (tables, the keyword tokenizer, the vector format) needs a new SCHEMA_VERSION.
_SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE sources(id TEXT PRIMARY KEY, type TEXT NOT NULL, label TEXT NOT NULL, url TEXT);
CREATE TABLE documents(
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    source_id TEXT NOT NULL REFERENCES sources(id),
    title TEXT NOT NULL,
    name TEXT NOT NULL,                              -- shown in citations: a file name or page title
    url TEXT,                                        -- NULL for local files
    media_type TEXT NOT NULL,
    release TEXT,                                    -- product release it describes, when known
    pages INTEGER,
    content_sha256 TEXT NOT NULL,
    retrieved_at TEXT,
    status TEXT NOT NULL DEFAULT 'current' CHECK (status IN ('current', 'stale')));
CREATE TABLE document_locations(                     -- every place an identical document is found
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    source_id TEXT NOT NULL,
    location TEXT NOT NULL,                          -- path inside the source, or URL; never an absolute local path
    collection TEXT,
    PRIMARY KEY (source_id, location));
CREATE TABLE passages(
    id INTEGER PRIMARY KEY,                          -- internal only; see `key`
    key TEXT NOT NULL UNIQUE,                        -- stable reference (references.py)
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    ord INTEGER NOT NULL,
    title TEXT NOT NULL, section TEXT NOT NULL, text TEXT NOT NULL,
    page_start INTEGER, page_end INTEGER,            -- paged documents
    anchor TEXT);                                    -- web pages
CREATE INDEX passages_document ON passages(document_id, ord);
CREATE TABLE vectors(passage_id INTEGER PRIMARY KEY REFERENCES passages(id) ON DELETE CASCADE, v BLOB NOT NULL);
CREATE TABLE reference_aliases(alias TEXT PRIMARY KEY, key TEXT NOT NULL);  -- older references still in use elsewhere
CREATE VIRTUAL TABLE passages_fts USING fts5(
    title, section, text, content='passages', content_rowid='id', tokenize="porter unicode61 tokenchars '_'");
CREATE TRIGGER passages_added AFTER INSERT ON passages BEGIN
    INSERT INTO passages_fts(rowid, title, section, text) VALUES (new.id, new.title, new.section, new.text);
END;
CREATE TRIGGER passages_removed AFTER DELETE ON passages BEGIN
    INSERT INTO passages_fts(passages_fts, rowid, title, section, text)
    VALUES ('delete', old.id, old.title, old.section, old.text);
END;
"""

REQUIRED_META = ("schema_version", "kb_id", "kb_uid", "model_fingerprint", "vector_dimension")


def create(path: Path) -> sqlite3.Connection:
    if path.exists():
        raise KnowledgeError(f"{path} already exists")
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(_SCHEMA)
    return con


def open_candidate(path: Path) -> sqlite3.Connection:
    """For changing a copy that is not live yet."""
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def open_readonly(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise KnowledgeError(f"index not found: {path}")
    con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def read_meta(con: sqlite3.Connection) -> dict[str, str]:
    try:
        return {r[0]: r[1] for r in con.execute("SELECT key, value FROM meta")}
    except sqlite3.DatabaseError as e:
        raise KnowledgeError(f"this is not a readable index: {e}") from e


def write_meta(con: sqlite3.Connection, **values) -> None:
    con.executemany("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", [(k, str(v)) for k, v in values.items()])


def check_identity(meta: dict, kb_id: str, kb_uid: str) -> None:
    """Refuse an index this engine cannot read, or one that belongs to another knowledge base."""
    schema = meta.get("schema_version")
    if schema != SCHEMA_VERSION:
        raise KnowledgeError(f"the index of {kb_id!r} uses format {schema}; this engine reads format {SCHEMA_VERSION}",
                             "update the engine, or sync the knowledge base again")
    missing = [k for k in REQUIRED_META if k not in meta]
    if missing:
        raise KnowledgeError(f"the index of {kb_id!r} is incomplete: {', '.join(missing)} missing")
    if (meta["kb_id"], meta["kb_uid"]) != (kb_id, kb_uid):
        raise KnowledgeError(f"the index in {kb_id!r} belongs to another knowledge base ({meta['kb_id']!r})",
                             "restore an earlier version of this knowledge base")


def check_model(meta: dict, fingerprint: str) -> None:
    """Questions and passages must be embedded by the same model, or semantic results are silently wrong."""
    if meta["model_fingerprint"] != fingerprint:
        raise KnowledgeError(f"the index of {meta['kb_id']!r} was built with another embedding model "
                             f"({meta['model_fingerprint']}, installed: {fingerprint})",
                             "install the matching engine, or sync the knowledge base again")


def counts(con: sqlite3.Connection) -> dict[str, int]:
    return {name: con.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in ("documents", "passages")}


def problems(con: sqlite3.Connection, deep: bool = False) -> list[str]:
    """What is structurally wrong. `deep` also verifies the keyword index, which needs a writable connection."""
    checks = {
        "passages without a vector": "SELECT count(*) FROM passages p LEFT JOIN vectors v ON v.passage_id = p.id "
                                     "WHERE v.passage_id IS NULL",
        "vectors without a passage": "SELECT count(*) FROM vectors WHERE passage_id NOT IN (SELECT id FROM passages)",
        "vectors of the wrong size": "SELECT count(*) FROM vectors WHERE length(v) != 2 * (SELECT CAST(value AS INTEGER) "
                                     "FROM meta WHERE key = 'vector_dimension')",
        "passages without a document": "SELECT count(*) FROM passages WHERE document_id NOT IN (SELECT id FROM documents)",
        "documents without a location": "SELECT count(*) FROM documents "
                                       "WHERE id NOT IN (SELECT document_id FROM document_locations)",
        "documents without a source": "SELECT count(*) FROM documents WHERE source_id NOT IN (SELECT id FROM sources)",
    }
    found = []
    try:
        state = con.execute("PRAGMA quick_check").fetchone()[0]
        if state != "ok":
            found.append(f"database damaged: {state}")
        for name, sql in checks.items():
            n = con.execute(sql).fetchone()[0]
            if n:
                found.append(f"{n} {name}")
        if deep:
            con.execute("INSERT INTO passages_fts(passages_fts) VALUES ('integrity-check')")
    except sqlite3.DatabaseError as e:
        found.append(f"database damaged: {e}")
    return found


def read_locations(con: sqlite3.Connection) -> dict[tuple[str, str], str]:
    """{(source id, location): content sha256}"""
    source = "l.source_id" if _has_location_source(con) else "d.source_id"
    return {(r[0], r[1]): r[2] for r in con.execute(
        f"SELECT {source}, l.location, d.content_sha256 FROM document_locations l JOIN documents d ON d.id = l.document_id")}


def _has_location_source(con: sqlite3.Connection) -> bool:
    return any(r["name"] == "source_id" for r in con.execute("PRAGMA table_info(document_locations)"))


def upgrade(con: sqlite3.Connection) -> None:
    """Indexes made before 1.0.0a2 do not say which source a location is in. They had only one. Readers do not mind."""
    if _has_location_source(con):
        return
    definition = _SCHEMA[_SCHEMA.index("CREATE TABLE document_locations("):]
    con.execute("ALTER TABLE document_locations RENAME TO old_locations")
    con.execute(definition[:definition.index("));") + 2])
    con.execute("INSERT INTO document_locations(document_id, source_id, location, collection) SELECT l.document_id, "
                "d.source_id, l.location, l.collection FROM old_locations l JOIN documents d ON d.id = l.document_id")
    con.execute("DROP TABLE old_locations")


def compact(con: sqlite3.Connection) -> None:
    con.execute("INSERT INTO passages_fts(passages_fts) VALUES ('optimize')")
    con.commit()
    con.execute("VACUUM")
