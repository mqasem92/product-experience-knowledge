"""Changes to a copy of the index, one document at a time. A place is (source id, location)."""
from __future__ import annotations

import sqlite3
import time
from urllib.parse import urlsplit

from ..indexing import references
from ..parsing import ParsedDocument

Place = tuple[str, str]


def key_of(place: Place) -> str:
    return references.document_key(*place)


def _name(place: Place) -> str:
    if url := _url(place):
        parts = urlsplit(url)
        return parts.path.strip("/") or parts.netloc
    return place[1].rsplit("/", 1)[-1]


def _url(place: Place) -> str | None:
    return place[1] if "://" in place[1] else None


def add(con: sqlite3.Connection, parsed: ParsedDocument, media_type: str, place: Place, key: str, sha256: str) -> None:
    document_id = con.execute(
        "INSERT INTO documents(key, source_id, title, name, url, media_type, pages, content_sha256, retrieved_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (key, place[0], parsed.title, _name(place), _url(place), media_type, parsed.pages, sha256,
         time.strftime("%Y-%m-%dT%H:%M:%S"))).lastrowid
    keys = references.passage_keys(key, (p.text for p in parsed.passages))
    con.executemany(
        "INSERT INTO passages(key, document_id, ord, title, section, text, page_start, page_end) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [(k, document_id, i, parsed.title, p.section, p.text, p.page_start, p.page_end)
         for i, (k, p) in enumerate(zip(keys, parsed.passages))])


def remove(con: sqlite3.Connection, document_id: int) -> None:
    con.execute("DELETE FROM passages WHERE document_id = ?", (document_id,))
    con.execute("DELETE FROM documents WHERE id = ?", (document_id,))


def set_aside(con: sqlite3.Connection, document_id: int) -> None:
    """Free the keys of a document that is about to move, so that another may take its place."""
    con.execute("UPDATE documents SET key = 'moving-' || id WHERE id = ?", (document_id,))
    con.execute("UPDATE passages SET key = 'moving-' || id WHERE document_id = ?", (document_id,))


def move(con: sqlite3.Connection, document_id: int, old_key: str, place: Place, key: str) -> None:
    """The same content in another place: new keys, and the old references keep working."""
    con.execute("UPDATE documents SET key = ?, source_id = ?, name = ?, url = ? WHERE id = ?",
                (key, place[0], _name(place), _url(place), document_id))
    rows = con.execute("SELECT id, text FROM passages WHERE document_id = ? ORDER BY ord", (document_id,)).fetchall()
    texts = [r["text"] for r in rows]
    old, new = references.passage_keys(old_key, texts), references.passage_keys(key, texts)
    con.executemany("UPDATE passages SET key = ? WHERE id = ?", [(n, r["id"]) for n, r in zip(new, rows)])
    con.execute("CREATE TEMP TABLE renamed(old TEXT PRIMARY KEY, new TEXT NOT NULL)")
    con.executemany("INSERT INTO renamed VALUES (?, ?)", zip(old, new))
    con.execute("UPDATE reference_aliases SET key = (SELECT new FROM renamed WHERE old = key) "
                "WHERE key IN (SELECT old FROM renamed)")
    con.execute("INSERT OR REPLACE INTO reference_aliases(alias, key) SELECT old, new FROM renamed")
    con.execute("DROP TABLE renamed")


def succeed(con: sqlite3.Connection, old_key: str, old_passages: list[str], new_key: str) -> int:
    """Document `new_key` is the next edition of the removed `old_key`. References to passages whose text is exactly the
    same now lead to the new edition; the others say that the text has changed. Returns how many are the same."""
    there = {r[0] for r in con.execute("SELECT p.key FROM passages p JOIN documents d ON d.id = p.document_id WHERE d.key = ?",
                                       (new_key,))}
    pairs = [(old, new) for old in old_passages if (new := f"{new_key}-{old.partition('-')[2]}") in there]
    for old, new in [*pairs, (old_key, new_key)]:  # the last one lets a lost reference name the document
        con.execute("UPDATE reference_aliases SET key = ? WHERE key = ?", (new, old))
        con.execute("INSERT OR REPLACE INTO reference_aliases(alias, key) VALUES (?, ?)", (old, new))
    return len(pairs)


def set_locations(con: sqlite3.Connection, contents: dict[Place, str], collections: dict[Place, str | None]) -> None:
    """`contents`: place -> content sha256. `collections`: for the places that were listed in this sync."""
    ids = {r["content_sha256"]: r["id"] for r in con.execute("SELECT id, content_sha256 FROM documents")}
    before = {(r[0], r[1]): r[2] for r in con.execute("SELECT source_id, location, collection FROM document_locations")}
    con.execute("DELETE FROM document_locations")
    con.executemany("INSERT INTO document_locations(document_id, source_id, location, collection) VALUES (?, ?, ?, ?)",
                    [(ids[sha], *place, collections.get(place, before.get(place))) for place, sha in contents.items()])
