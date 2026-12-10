"""Vectors computed by a sync that has not finished. If it is interrupted or refused, the next one does not repeat them."""
from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

NAME = ".vectors.sqlite"
_SAVE_EVERY = 50


class VectorCache:
    """A convenience only: if it cannot be used, vectors are simply computed again."""

    def __init__(self, kb_folder: Path, model_fingerprint: str):
        self._path = kb_folder / NAME
        self._model = model_fingerprint
        self._unsaved = 0
        try:
            self._con = self._open()
        except sqlite3.DatabaseError:  # damaged
            self._path.unlink(missing_ok=True)
            self._con = self._open()

    def _open(self) -> sqlite3.Connection:
        con = sqlite3.connect(self._path)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS vectors(id BLOB PRIMARY KEY, v BLOB NOT NULL)")
        except sqlite3.DatabaseError:
            con.close()
            raise
        return con

    def _id(self, passage: tuple[str, str, str]) -> bytes:
        return hashlib.sha256("\0".join((self._model, *passage)).encode("utf-8")).digest()

    def get(self, passage: tuple[str, str, str]) -> bytes | None:
        row = self._con.execute("SELECT v FROM vectors WHERE id = ?", (self._id(passage),)).fetchone()
        return row[0] if row else None

    def put(self, passage: tuple[str, str, str], vector: bytes) -> None:
        self._con.execute("INSERT OR REPLACE INTO vectors VALUES (?, ?)", (self._id(passage), vector))
        self._unsaved += 1
        if self._unsaved >= _SAVE_EVERY:
            self._con.commit()
            self._unsaved = 0

    def close(self) -> None:
        self._con.commit()
        self._con.close()

    @staticmethod
    def delete(kb_folder: Path) -> None:
        try:
            (kb_folder / NAME).unlink(missing_ok=True)
        except OSError:
            pass
