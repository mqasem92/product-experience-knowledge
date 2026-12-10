"""Where documents come from. Each type of source is one module. Sources only find and read; they decide nothing."""
from __future__ import annotations

from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from ..errors import KnowledgeError
from .base import Discovery, Item, Source
from .folder import FolderSource
from .pages import Survey, WebSource
from .web import remove_other_downloads

__all__ = ["Discovery", "Item", "Source", "Survey", "WebSource", "open_source", "remove_other_downloads", "web_type"]

_WEB_TYPES = ("llms-txt", "sitemap", "web-page")


def open_source(source: dict, kb_folder: Path,
                progress: Callable[[str, int, int], None] = lambda what, done, total: None) -> Source:
    """`source`: one entry of kb.json."""
    if source["type"] == "folder":
        return FolderSource((kb_folder / source["path"]).resolve())
    if source["type"] in _WEB_TYPES:
        return WebSource(source, kb_folder, progress)
    raise KnowledgeError(f"unknown type of source: {source['type']!r}", "update the engine")


def web_type(url: str) -> str:
    """What kind of source an address is, judged by its name."""
    path = urlsplit(url).path.lower()
    if path.endswith("llms.txt"):
        return "llms-txt"
    return "sitemap" if path.endswith((".xml", ".txt")) else "web-page"
