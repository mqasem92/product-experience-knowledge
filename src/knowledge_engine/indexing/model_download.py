"""Installs the embedding model: once, from the internet. The exact files are fixed by their checksums."""
from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

from ..errors import KnowledgeError
from ..files import replace, sha256_file

# BAAI/bge-small-en-v1.5 (MIT license), in the ONNX form published by Xenova
_URL = "https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/main/"
_FILES = {
    "model_quantized.onnx": ("onnx/model_quantized.onnx", "6c9c6101a956d62dfb5e7190c538226c0c5bb9cb27b651234b6df063ee7dbfe4"),
    "tokenizer.json": ("tokenizer.json", "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"),
    "config.json": ("config.json", "fa73f90bf92c8cace1fbcb709626306f2bdbc9ea3e5b5f94b440df9b6aa56350"),
}


def install(folder: Path) -> list[str]:
    """The names of the files that had to be downloaded."""
    folder.mkdir(parents=True, exist_ok=True)
    downloaded = []
    for name, (remote, checksum) in _FILES.items():
        target = folder / name
        if target.is_file() and sha256_file(target) == checksum:
            continue
        try:
            with urllib.request.urlopen(_URL + remote, timeout=120) as answer:
                data = answer.read()
        except OSError as e:
            raise KnowledgeError(f"the embedding model could not be downloaded: {e}", "check the internet connection") from e
        if hashlib.sha256(data).hexdigest() != checksum:
            raise KnowledgeError(f"the downloaded file {name} is not the expected one; it was not installed")
        temporary = folder / f".{name}.partial"
        temporary.write_bytes(data)
        replace(temporary, target)
        downloaded.append(name)
    return downloaded
