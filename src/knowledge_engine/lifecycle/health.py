"""Is a knowledge base, or the installation, in working order?"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..errors import KnowledgeError
from ..files import sha256_file
from ..indexing import store
from ..indexing.embedder import Embedder
from . import knowledge_base
from .knowledge_base import KnowledgeBase
from .state import SyncState


@dataclass
class Status:
    id: str
    title: str = ""
    version: int | None = None
    installed: bool = False        # came in a package
    documents: int = 0
    passages: int = 0
    synced_at: str | None = None   # when the live content was made
    checked_at: str | None = None  # when the sources were last looked at
    bytes: int = 0                 # used by all versions
    attention: list[str] = field(default_factory=list)  # what the last sync could not do
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {**asdict(self), "healthy": not self.problems}


def check(folder: Path, embedder: Embedder, thorough: bool = False) -> Status:
    """Never raises for a damaged knowledge base: it reports it, so one cannot hide the others."""
    status = Status(folder.name)
    try:
        kb = KnowledgeBase.load(folder)
        status.title, status.installed = kb.title, kb.installed
        state = SyncState.load(folder)
        status.checked_at, status.attention = state.checked_at, state.problems
        status.bytes = kb.versions.size()
        version = kb.versions.current()
        if version is None:
            status.notes.append("no index yet")
            return status
        status.version = version.number
        con = store.open_readonly(version.index)
        try:
            meta = store.read_meta(con)
            store.check_identity(meta, kb.id, kb.uid)
            status.synced_at = meta.get("synced_at")
            c = store.counts(con)
            status.documents, status.passages = c["documents"], c["passages"]
            store.check_model(meta, embedder.fingerprint)
            if thorough:
                status.problems += store.problems(con)
        finally:
            con.close()
        if thorough:
            _thorough(kb, version, status)
    except KnowledgeError as e:
        status.problems.append(str(e))
    except Exception as e:  # for example a file that is not a database
        status.problems.append(f"cannot be read: {e}")
    return status


def _thorough(kb: KnowledgeBase, version, status: Status) -> None:
    if sha256_file(version.index) != version.info().get("index_sha256"):
        status.problems.append(f"version {version.number} has been altered since it was published")
    unfinished = len(kb.versions.unfinished())
    if unfinished:
        status.notes.append(f"{unfinished} unfinished sync folder(s) will be removed by the next sync")
    for source in kb.sources:
        if source["type"] == "folder" and not kb.source_path(source).is_dir():
            status.notes.append(f"source {source['id']!r}: folder not found ({kb.source_path(source)}); search still works")


def all_statuses(home: Path, embedder: Embedder, thorough: bool = False) -> list[Status]:
    return [check(home / kb_id, embedder, thorough) for kb_id in knowledge_base.ids(home)]
