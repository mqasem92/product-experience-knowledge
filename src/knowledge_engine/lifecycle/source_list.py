"""Which sources a knowledge base has. Changing the list changes nothing else until the next sync."""
from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from ..errors import KnowledgeError
from . import knowledge_base
from .knowledge_base import KnowledgeBase


def add_folder(kb: KnowledgeBase, folder: Path, label: str | None = None) -> dict:
    """The new entry. Refuses a folder that is, or is part of, another knowledge base's: products stay separate."""
    _check_maintained(kb)
    folder = folder.resolve()
    if not folder.is_dir():
        hint = "give the folder that contains it" if folder.exists() else ""
        raise KnowledgeError(f"this is not a folder: {folder}", hint)
    _check_overlap(kb, folder)
    source = {"id": _new_id(kb, folder.name), "type": "folder", "label": label or folder.name,
              "path": _stored_path(kb, folder)}
    kb.sources.append(source)
    kb.save()
    return source


def add_web(kb: KnowledgeBase, url: str, kind: str, label: str | None, exclude: list[str], max_pages: int) -> dict:
    """The new entry; or, if the address is there already, that one with the new settings."""
    _check_maintained(kb)
    for kb_id in knowledge_base.ids(kb.folder.parent):
        try:
            other = KnowledgeBase.load(kb.folder.parent / kb_id)
        except KnowledgeError:
            continue  # damaged; `kb doctor` reports it
        if kb_id != kb.id and url in [s.get("url") for s in other.sources]:
            raise KnowledgeError(f"{url} already belongs to knowledge base {kb_id!r}")
    source = next((s for s in kb.sources if s.get("url") == url), None)
    if source is None:
        host = urlsplit(url).netloc
        source = {"id": _new_id(kb, host), "type": kind, "label": host, "url": url}
        kb.sources.append(source)
    source |= {"label": label or source["label"], "exclude": exclude, "max_pages": max_pages}
    kb.save()
    return source


def remove(kb: KnowledgeBase, source_id: str) -> None:
    if source_id not in [s["id"] for s in kb.sources]:
        raise KnowledgeError(f"{kb.id!r} has no source {source_id!r}",
                             f"it has: {', '.join(s['id'] for s in kb.sources) or 'none'}")
    kb.sources = [s for s in kb.sources if s["id"] != source_id]
    kb.save()


def _check_maintained(kb: KnowledgeBase) -> None:
    if kb.installed:
        raise KnowledgeError(f"{kb.id!r} came in a package and is updated with: kb install <package>",
                             "for your own documents, create another knowledge base: kb create <name>")


def _overlap(a: Path, b: Path) -> bool:
    return a.is_relative_to(b) or b.is_relative_to(a)


def _check_overlap(kb: KnowledgeBase, folder: Path) -> None:
    home = kb.folder.parent
    if home.resolve().is_relative_to(folder):
        raise KnowledgeError(f"{folder} contains the knowledge bases themselves", "choose a folder inside it")
    for kb_id in knowledge_base.ids(home):
        try:
            other = kb if kb_id == kb.id else KnowledgeBase.load(home / kb_id)
        except KnowledgeError:
            continue  # damaged; `kb doctor` reports it
        if other is not kb and folder.is_relative_to(other.folder.resolve()):
            raise KnowledgeError(f"{folder} belongs to knowledge base {kb_id!r}")
        for s in other.sources:
            if s["type"] == "folder" and _overlap(other.source_path(s), folder):
                raise KnowledgeError(f"{folder} is already covered by source {s['id']!r} of {kb_id!r}")
    for private in (kb.folder / "versions",):
        if _overlap(private.resolve(), folder):
            raise KnowledgeError(f"{folder} contains the index itself", "choose a folder with documents only")


def _new_id(kb: KnowledgeBase, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:36].strip("-") or "folder"
    taken = {s["id"] for s in kb.sources}
    return next(i for i in [base, *(f"{base}-{n}" for n in range(2, 100))] if i not in taken)


def _stored_path(kb: KnowledgeBase, folder: Path) -> str:
    """Relative inside the project, so that it also works on another computer."""
    if folder.is_relative_to(kb.folder.parent.parent.resolve()):
        return Path(os.path.relpath(folder, kb.folder.resolve())).as_posix()
    return str(folder)
