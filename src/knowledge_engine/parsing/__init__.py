"""Turns files into passages. Each format is one module with a VERSION and a parse function."""
from __future__ import annotations

import hashlib
import json

from . import markdown, pdf
from .document import ParsedDocument, ParsedPassage, ParseError

__all__ = ["ParsedDocument", "ParsedPassage", "ParseError", "parse", "parser_signature"]

# media type -> (name, also the key of its settings in kb.json; module)
_PARSERS = {"application/pdf": ("pdf", pdf), "text/markdown": ("markdown", markdown)}
_MIN_CHARACTERS = 40           # in a document
_MIN_CHARACTERS_PER_PAGE = 25  # below this, pages are probably pictures of text


def parser_signature(media_type: str, settings: dict) -> str:
    """Changes when the same file would be parsed differently: documents parsed with another one are parsed again."""
    name, module = _PARSERS[media_type]
    own = json.dumps(settings.get(name, {}), sort_keys=True)
    return f"{name}/{module.VERSION}/{hashlib.sha256(own.encode('utf-8')).hexdigest()[:8]}"


def parse(data: bytes, file_name: str, media_type: str, settings: dict) -> ParsedDocument:
    name, module = _PARSERS[media_type]
    try:
        document = module.parse(data, file_name, **settings.get(name, {}))
    except ParseError:
        raise
    except Exception as e:  # parsers meet files damaged in every possible way
        raise ParseError(f"cannot be read ({e})") from e
    length = sum(len(p.text) for p in document.passages)
    if length < _MIN_CHARACTERS or length < _MIN_CHARACTERS_PER_PAGE * (document.pages or 0):
        raise ParseError("has almost no text (scanned pictures of text cannot be read)")
    return document
