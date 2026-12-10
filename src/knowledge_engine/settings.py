"""Where things are. The only module that reads environment variables."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]


def home() -> Path:
    """The folder that holds the knowledge bases."""
    return Path(os.environ.get("KB_HOME") or PROJECT / "knowledge-bases").resolve()


def model_dir() -> Path:
    """The folder that holds the embedding model."""
    return Path(os.environ.get("KB_MODEL") or PROJECT / "models" / "bge-small-en-v1.5").resolve()


def embedding_threads() -> int:
    return int(os.environ.get("KB_THREADS", "0")) or min(8, os.cpu_count() or 4)
