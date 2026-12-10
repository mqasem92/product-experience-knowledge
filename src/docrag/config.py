"""Paths and tunables. Everything is relative to the repo root so the project is portable."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("DOCRAG_ROOT", Path(__file__).resolve().parents[2]))
DOCS_DIR = Path(os.environ.get("DOCRAG_DOCS", ROOT / "documents"))
INDEX_PATH = Path(os.environ.get("DOCRAG_INDEX", ROOT / "index" / "docrag.sqlite"))
MODEL_DIR = Path(os.environ.get("DOCRAG_MODEL", ROOT / "models" / "bge-small-en-v1.5"))

MODEL_NAME = "BAAI/bge-small-en-v1.5 (int8 ONNX, Xenova export)"
MODEL_FILE = "model_quantized.onnx"
# bge query-side instruction (recommended by BAAI for short query -> passage retrieval)
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
MAX_SEQ_LEN = 512

# Chunking (characters). ~1800 chars ~= 400-450 WordPiece tokens -> fits the 512 model window.
CHUNK_MAX_CHARS = 1800
CHUNK_MIN_CHARS = 500  # sections smaller than this are merged with the following section
CHUNKER_VERSION = "2"  # bump to force a full rebuild (chunking or index schema changed)
# Layout of the SQLite index that the retrieval engine reads (tables, FTS tokenizer, vector format).
# Bump on any change an older engine could not read; engines refuse indexes with a different value.
INDEX_SCHEMA_VERSION = "1"

# Present only in an exported runtime bundle (see docs/INTEGRATION.md).
MANIFEST_PATH = ROOT / "manifest.json"

# Rough Claude-token estimate for English technical prose (conservative).
CHARS_PER_TOKEN = 3.5

# Outline sections that are boilerplate in every Informatica guide -> not indexed.
SKIP_SECTIONS = {"table of contents", "contents", "preface", "index"}
