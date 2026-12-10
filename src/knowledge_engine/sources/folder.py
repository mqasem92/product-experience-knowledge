"""A folder on this computer, with its subfolders and zip files."""
from __future__ import annotations

import os
import unicodedata
import zipfile
from pathlib import Path

from ..errors import KnowledgeError
from .base import Discovery, Item

MEDIA_TYPES = {".pdf": "application/pdf", ".md": "text/markdown", ".markdown": "text/markdown"}
_IGNORED = {"thumbs.db", "desktop.ini", "__macosx"}


def _ignored(name: str) -> bool:
    return name.startswith((".", "~$")) or name.lower() in _IGNORED


def _media_type(name: str) -> str | None:
    return MEDIA_TYPES.get(os.path.splitext(name)[1].lower())


class FolderSource:
    def __init__(self, root: Path):
        self.root = root

    def discover(self) -> Discovery:
        if not self.root.is_dir():
            raise KnowledgeError(f"folder not found: {self.root}", "reconnect the drive, or restore the folder")
        found = Discovery()

        def incomplete(what: object, why: object):
            found.complete = False
            found.warnings.append(f"cannot be opened: {what} ({why})")

        for folder, subfolders, names in os.walk(self.root, onerror=lambda e: incomplete(e.filename, e.strerror)):
            subfolders[:] = sorted(d for d in subfolders if not _ignored(d))
            for name in sorted(n for n in names if not _ignored(n)):
                path = Path(folder, name)
                location = unicodedata.normalize("NFC", path.relative_to(self.root).as_posix())
                collection = location.split("/")[0] if "/" in location else None
                try:
                    if name.lower().endswith(".zip"):
                        self._zip(path, location, collection, found)
                    elif media_type := _media_type(name):
                        st = path.stat()
                        found.items.append(Item(location, f"{st.st_size}:{st.st_mtime_ns}", media_type,
                                                path.read_bytes, collection))
                    else:
                        found.unsupported.append(location)
                except (OSError, zipfile.BadZipFile) as e:
                    incomplete(location, e)
        return found

    @staticmethod
    def _zip(path: Path, location: str, collection: str | None, found: Discovery) -> None:
        with zipfile.ZipFile(path) as z:
            members = z.infolist()
        for m in members:
            if m.is_dir() or any(_ignored(part) for part in m.filename.split("/")):
                continue
            inside = f"{location}!/{unicodedata.normalize('NFC', m.filename)}"
            if media_type := _media_type(m.filename):
                found.items.append(Item(inside, f"{m.file_size}:{m.CRC:08x}", media_type,
                                        lambda m=m: _read_member(path, m), collection))
            else:
                found.unsupported.append(inside)


def _read_member(path: Path, member: zipfile.ZipInfo) -> bytes:
    with zipfile.ZipFile(path) as z:
        return z.read(member)
