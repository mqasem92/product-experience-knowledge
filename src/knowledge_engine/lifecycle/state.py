"""What the last sync learned, so that the next one can skip unchanged files (sync-state.json).

Only facts about files, never about which index version is live. It may be lost, or stay behind after a rollback,
without any harm: the next sync then reads the files again.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..errors import KnowledgeError
from ..files import read_json, write_json

NAME = "sync-state.json"


@dataclass
class SyncState:
    checked_at: str | None = None
    files: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # source -> location -> [signature, sha256]
    unreadable: dict[str, list[str]] = field(default_factory=dict)        # sha256 -> [parser signature, reason]
    problems: list[str] = field(default_factory=list)                     # shown by `kb status`

    @classmethod
    def load(cls, kb_folder: Path) -> SyncState:
        try:
            return cls(**read_json(kb_folder / NAME))
        except (KnowledgeError, TypeError, OSError):
            return cls()

    def save(self, kb_folder: Path) -> None:
        write_json(kb_folder / NAME, asdict(self))

    def sha256(self, source_id: str, location: str, signature: str) -> str | None:
        known = self.files.get(source_id, {}).get(location)
        return known[1] if known and known[0] == signature else None
