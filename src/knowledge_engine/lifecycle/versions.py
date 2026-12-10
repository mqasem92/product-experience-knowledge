"""Index versions of one knowledge base.

    <knowledge base>/current.json           which version is live: {"version": 3, "highest": 3}
    <knowledge base>/versions/3/index.sqlite
    <knowledge base>/versions/3/info.json   when and why it was made, and its checksum

A published version is never changed. Going live, or back, only rewrites current.json, so an index can be replaced
while other processes have it open (Windows refuses to replace an open file), and a failure leaves the live one alone.
"""
from __future__ import annotations

import shutil
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from ..errors import KnowledgeError
from ..files import read_json, replace, sha256_file, write_json

CANDIDATE_PREFIX = ".candidate-"


@dataclass(frozen=True)
class Version:
    number: int
    folder: Path

    @property
    def index(self) -> Path:
        return self.folder / "index.sqlite"

    def info(self) -> dict:
        return read_json(self.folder / "info.json")


class VersionStore:
    def __init__(self, knowledge_base: Path):
        self.folder = knowledge_base / "versions"
        self.pointer = knowledge_base / "current.json"

    def _pointer(self) -> dict:
        if not self.pointer.exists():
            return {}
        data = read_json(self.pointer)
        if not all(isinstance(data.get(k), int) for k in ("version", "highest")):
            raise KnowledgeError(f"{self.pointer} is damaged")
        return data

    def numbers(self) -> list[int]:
        if not self.folder.is_dir():
            return []
        return sorted(int(p.name) for p in self.folder.iterdir() if p.is_dir() and p.name.isdigit())

    def current(self) -> Version | None:
        """The live version; None if nothing has been published yet."""
        number = self._pointer().get("version")
        return None if number is None else self._get(number)

    def _get(self, number: int) -> Version:
        version = Version(number, self.folder / str(number))
        if not version.index.is_file():
            raise KnowledgeError(f"version {number} is missing from {self.folder}",
                                 f"available versions: {', '.join(map(str, self.numbers())) or 'none'}")
        return version

    def unfinished(self) -> list[Path]:
        """Candidates left behind by a crash."""
        return sorted(self.folder.glob(CANDIDATE_PREFIX + "*")) if self.folder.is_dir() else []

    @contextmanager
    def candidate(self) -> Iterator[Path]:
        """A private folder to build index.sqlite in. Discarded unless published."""
        path = self.folder / f"{CANDIDATE_PREFIX}{uuid.uuid4().hex[:8]}"
        path.mkdir(parents=True)
        try:
            yield path
        finally:
            shutil.rmtree(path, ignore_errors=True)

    def publish(self, candidate: Path, info: dict, number: int | None = None) -> Version:
        """Turn a candidate into the next version and make it live. Numbers are never reused."""
        index = candidate / "index.sqlite"
        if not index.is_file():
            raise KnowledgeError(f"nothing to publish: {index} does not exist")
        pointer = self._pointer()
        lowest = max([pointer.get("highest", 0), *self.numbers()]) + 1
        number = lowest if number is None else number
        if number < lowest:
            raise KnowledgeError(f"version {number} already exists or was used before")
        write_json(candidate / "info.json", {
            "version": number, "published_at": time.strftime("%Y-%m-%dT%H:%M:%S"), **info,
            "index_sha256": sha256_file(index), "index_bytes": index.stat().st_size})
        replace(candidate, self.folder / str(number))
        write_json(self.pointer, {"version": number, "highest": number})
        return self._get(number)

    def switch_to(self, number: int) -> Version:
        version = self._get(number)
        write_json(self.pointer, {"version": number, "highest": max(number, self._pointer().get("highest", 0))})
        return version
