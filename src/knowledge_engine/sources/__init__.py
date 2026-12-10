"""Where documents come from. Each type of source is one module. Sources only find and read; they decide nothing."""
from __future__ import annotations

from pathlib import Path

from ..errors import KnowledgeError
from .base import Discovery, Item, Source
from .folder import FolderSource

__all__ = ["Discovery", "Item", "Source", "open_source"]


def open_source(source: dict, kb_folder: Path) -> Source:
    """`source`: one entry of kb.json."""
    if source["type"] == "folder":
        return FolderSource((kb_folder / source["path"]).resolve())
    raise KnowledgeError(f"unknown type of source: {source['type']!r}", "update the engine")
