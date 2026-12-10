"""A knowledge base: one product's documentation, with its own sources, index versions and test questions."""
from __future__ import annotations

import re
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from filelock import FileLock, Timeout

from .. import settings
from ..errors import KnowledgeError
from ..files import read_json, write_json
from .versions import VersionStore

DEFAULT_KEPT_VERSIONS = 3
DEFAULT_RELEVANCE_CUTOFF = 0.65
FORMAT = "knowledge-base/1"
CONFIG = "kb.json"
_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def valid_id(value: object) -> bool:
    return isinstance(value, str) and len(value) <= 40 and _ID.fullmatch(value) is not None


@dataclass
class KnowledgeBase:
    folder: Path
    uid: str                    # made once: tells apart two knowledge bases that share an id
    title: str
    description: str = ""       # helps an assistant decide whether to search it
    aliases: list[str] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    parsing: dict = field(default_factory=dict)  # settings for a file format, for example {"pdf": {...}}
    keep_versions: int = DEFAULT_KEPT_VERSIONS   # the live one and those before it; at least 2
    relevance_cutoff: float = DEFAULT_RELEVANCE_CUTOFF  # results less similar to the question carry a warning
    installed: bool = False     # it came in a package: updated by installing the next one, not by syncing

    @property
    def id(self) -> str:
        return self.folder.name

    @property
    def versions(self) -> VersionStore:
        return VersionStore(self.folder)

    @property
    def questions(self) -> Path:
        return self.folder / "evaluation.jsonl"

    @contextmanager
    def lock(self) -> Iterator[None]:
        """One change at a time. Searching needs no lock. Released by the system if the process dies."""
        try:
            with FileLock(self.folder / ".lock", timeout=0):
                yield
        except Timeout:
            raise KnowledgeError(f"{self.id!r} is being changed by another command", "wait for it to finish") from None

    def source_path(self, source: dict) -> Path:
        return (self.folder / source["path"]).resolve()

    # ------------------------------------------------------------ kb.json
    @classmethod
    def load(cls, folder: Path) -> KnowledgeBase:
        path = folder / CONFIG
        data = read_json(path)

        def require(ok: bool, problem: str):
            if not ok:
                raise KnowledgeError(f"{path}: {problem}")

        require(data.get("format") == FORMAT, f"format is {data.get('format')!r}; this engine reads {FORMAT!r}")
        require(valid_id(data.get("id")), "id must be lowercase letters, digits and single hyphens")
        require(data["id"] == folder.name, f"id {data['id']!r} does not match its folder name {folder.name!r}")
        for key in ("uid", "title"):
            require(isinstance(data.get(key), str) and data[key].strip() != "", f"{key} is missing")
        sources = data.get("sources", [])
        require(isinstance(sources, list) and all(
            isinstance(s, dict) and valid_id(s.get("id")) and isinstance(s.get("type"), str) for s in sources),
            "every source needs an id and a type")
        require(len({s["id"] for s in sources}) == len(sources), "two sources have the same id")
        parsing = data.get("parsing", {})
        require(isinstance(parsing, dict) and all(isinstance(s, dict) for s in parsing.values()), "parsing is not valid")
        keep = data.get("keep_versions", DEFAULT_KEPT_VERSIONS)
        require(isinstance(keep, int) and keep >= 2, "keep_versions must be 2 or more")
        cutoff = data.get("relevance_cutoff", DEFAULT_RELEVANCE_CUTOFF)
        require(isinstance(cutoff, (int, float)) and 0 <= cutoff <= 1, "relevance_cutoff must be between 0 and 1")
        return cls(folder, data["uid"], data["title"], data.get("description", ""), list(data.get("aliases", [])), sources,
                   parsing, keep, cutoff, data.get("installed") is True)

    def save(self) -> None:
        optional = {**({"installed": True} if self.installed else {}),
                    **({"parsing": self.parsing} if self.parsing else {}),
                    **({"keep_versions": self.keep_versions} if self.keep_versions != DEFAULT_KEPT_VERSIONS else {}),
                    **({"relevance_cutoff": self.relevance_cutoff}
                       if self.relevance_cutoff != DEFAULT_RELEVANCE_CUTOFF else {})}
        write_json(self.folder / CONFIG, {
            "format": FORMAT, "id": self.id, "uid": self.uid, "title": self.title,
            "description": self.description, "aliases": self.aliases, "sources": self.sources, **optional})

    @classmethod
    def create(cls, home: Path, kb_id: str, title: str, **details) -> KnowledgeBase:
        if not valid_id(kb_id):
            raise KnowledgeError(f"{kb_id!r} cannot be used as a name",
                                 "use lowercase letters, digits and single hyphens, for example: my-product")
        folder = home / kb_id
        if (folder / CONFIG).exists():
            raise KnowledgeError(f"knowledge base {kb_id!r} already exists")
        folder.mkdir(parents=True, exist_ok=True)
        kb = cls(folder, str(uuid.uuid4()), title, **details)
        kb.save()
        return kb


# ------------------------------------------------------------------ finding them
def ids(home: Path | None = None) -> list[str]:
    home = home or settings.home()
    return sorted(p.parent.name for p in home.glob(f"*/{CONFIG}")) if home.is_dir() else []


def get(kb_id: str, home: Path | None = None) -> KnowledgeBase:
    home = home or settings.home()
    available = ids(home)
    if kb_id not in available:
        raise KnowledgeError(f"there is no knowledge base {kb_id!r}", f"available: {', '.join(available) or 'none'}")
    return KnowledgeBase.load(home / kb_id)
