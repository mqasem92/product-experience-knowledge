"""File operations that behave the same on Windows and macOS."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

from .errors import KnowledgeError


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise KnowledgeError(f"file not found: {path}") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise KnowledgeError(f"{path} is damaged: {e}") from e
    if not isinstance(data, dict):
        raise KnowledgeError(f"{path} is damaged: expected a JSON object")
    return data


def write_json(path: Path, data: dict) -> None:
    """Atomic: a reader, or a crash, sees the old file or the new one, never a part."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())  # on disk before it replaces the old file, in case the power fails
        replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def remove_folder(path: Path, parking: Path) -> bool:
    """Remove a folder, all or nothing: False if something in it is in use (Windows)."""
    try:
        replace(path, parking, seconds=0)
    except OSError:
        return False
    shutil.rmtree(parking, ignore_errors=True)
    return True


def replace(src: Path, dst: Path, seconds: float = 3.0) -> None:
    """os.replace, retried: Windows refuses for a moment while another process reads the file or scans it."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.02)
