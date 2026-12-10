"""Index versions of one knowledge base.

    <knowledge base>/current.json           which version is live: {"version": 3, "highest": 3}
    <knowledge base>/versions/3/index.sqlite
    <knowledge base>/versions/3/info.json   when and why it was made, and its checksum

A published version is never changed. Going live, or back, only rewrites current.json, so an index can be replaced
while other processes have it open (Windows refuses to replace an open file), and a failure leaves the live one alone.

Only the live version and the ones it came from are kept, up to a limit. The rest is removed after a successful sync.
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
from ..files import read_json, remove_folder, replace, sha256_file, write_json

CANDIDATE_PREFIX = ".candidate-"
_REMOVED_PREFIX = ".removed-"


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
        try:
            data = read_json(self.pointer)
        except KnowledgeError as e:
            raise KnowledgeError(str(e), self._recovery()) from e
        if not all(isinstance(data.get(k), int) for k in ("version", "highest")):
            raise KnowledgeError(f"{self.pointer} is damaged", self._recovery())
        return data

    def _recovery(self) -> str:
        numbers = self.numbers()
        return f"choose a version again: kb rollback {self.pointer.parent.name} --to {numbers[-1]}" if numbers else ""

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
        """Folders left behind by a crash."""
        if not self.folder.is_dir():
            return []
        return sorted(p for p in self.folder.iterdir() if p.name.startswith((CANDIDATE_PREFIX, _REMOVED_PREFIX)))

    def remove_unfinished(self) -> None:
        for path in self.unfinished():
            shutil.rmtree(path, ignore_errors=True)

    # ------------------------------------------------------------ keeping and removing
    def lineage(self) -> list[int]:
        """The live version, the one it was made from, and so on. Versions that were rolled back are not in it."""
        live = self.current()
        chain = [live.number] if live else []
        while chain:
            earlier = [n for n in self.numbers() if n < chain[-1]]
            try:
                came_from = read_json(self.folder / str(chain[-1]) / "info.json").get("previous")
            except KnowledgeError:
                came_from = None
            if came_from in earlier:
                chain.append(came_from)
            elif earlier and came_from is None:  # not recorded
                chain.append(earlier[-1])
            else:
                break
        return chain

    def removable(self, keep: int) -> list[int]:
        """Everything but the live version and the `keep` - 1 before it."""
        kept = set(self.lineage()[:max(keep, 2)])
        return [n for n in self.numbers() if n not in kept] if kept else []

    def clean_up(self, keep: int) -> tuple[list[int], list[int]]:
        """(removed, left because in use). Those in use go at the next clean-up."""
        removed, in_use = [], []
        for number in self.removable(keep):
            (removed if remove_folder(self.folder / str(number), self.folder / f"{_REMOVED_PREFIX}{number}")
             else in_use).append(number)
        return removed, in_use

    def size(self) -> int:
        """Bytes used by all versions."""
        return sum(p.stat().st_size for p in self.folder.rglob("*") if p.is_file()) if self.folder.is_dir() else 0

    @contextmanager
    def candidate(self) -> Iterator[Path]:
        """A private folder to build index.sqlite in. Discarded unless published."""
        path = self.folder / f"{CANDIDATE_PREFIX}{uuid.uuid4().hex[:8]}"
        path.mkdir(parents=True)
        try:
            yield path
        finally:
            shutil.rmtree(path, ignore_errors=True)

    def next_number(self) -> int:
        return max([self._pointer().get("highest", 0), *self.numbers()]) + 1

    def publish(self, candidate: Path, info: dict, number: int | None = None) -> Version:
        """Turn a candidate into the next version and make it live. Numbers are never reused."""
        index = candidate / "index.sqlite"
        if not index.is_file():
            raise KnowledgeError(f"nothing to publish: {index} does not exist")
        lowest = self.next_number()
        number = lowest if number is None else number
        if number < lowest:
            raise KnowledgeError(f"version {number} already exists or was used before")
        write_json(candidate / "info.json", {
            "version": number, "previous": self._pointer().get("version"),
            "published_at": time.strftime("%Y-%m-%dT%H:%M:%S"), **info,
            "index_sha256": sha256_file(index), "index_bytes": index.stat().st_size})
        replace(candidate, self.folder / str(number))
        write_json(self.pointer, {"version": number, "highest": number})
        return self._get(number)

    def switch_to(self, number: int) -> Version:
        version = self._get(number)
        try:
            highest = self._pointer().get("highest", 0)
        except KnowledgeError:  # damaged: this repairs it
            highest = 0
        write_json(self.pointer, {"version": number, "highest": max([highest, *self.numbers()])})
        return version
