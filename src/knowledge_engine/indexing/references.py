"""Stable passage references, for example  my-product:3f9a1c2e07-7b04d1aa90c2

    my-product     knowledge base id
    3f9a1c2e07     document: from its source and its path or URL
    7b04d1aa90c2   passage: from its text

The same text in the same document has the same reference on every machine and after every rebuild. A reference to text
that has since been edited is no longer found, so it can never silently point at different text.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from typing import Iterable

_SPACE = re.compile(r"\s+")
_LOCAL = re.compile(r"([0-9a-f]{10})-([0-9a-f]{12})")


def _digest(text: str, length: int) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def document_key(source_id: str, location: str) -> str:
    """`location`: a URL, or a path inside the source. Paths are normalized so that Windows and macOS agree."""
    if "://" not in location:
        location = location.replace("\\", "/")
    return _digest(f"{source_id}\0{unicodedata.normalize('NFC', location)}", 10)


def passage_keys(key: str, texts: Iterable[str]) -> list[str]:
    """Keys for a document's passages, in reading order. Identical passages are numbered by occurrence."""
    seen: Counter = Counter()
    keys = []
    for text in texts:
        text = _SPACE.sub(" ", unicodedata.normalize("NFC", text)).strip()
        seen[text] += 1
        keys.append(f"{key}-{_digest(text if seen[text] == 1 else f'{text}\0{seen[text]}', 12)}")
    return keys


def split(reference: str) -> tuple[str, str]:
    """'my-product:abc' -> ('my-product', 'abc')"""
    kb_id, _, local = reference.strip().partition(":")
    return kb_id, local


def document_of(local: str) -> str | None:
    """The document key inside a passage key; None if it is not one."""
    m = _LOCAL.fullmatch(local)
    return m.group(1) if m else None
