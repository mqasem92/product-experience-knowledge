"""The common form of a parsed document, whatever its format, and how it is divided into passages."""
from __future__ import annotations

import re
from dataclasses import dataclass

MAX_CHARACTERS = 1800  # about 450 tokens: fits the embedding model
MIN_CHARACTERS = 500   # shorter sections are merged with the next one


class ParseError(Exception):
    """This document cannot be used. The message says why."""


@dataclass(frozen=True)
class Block:
    """A paragraph, list, table or piece of code."""
    section: int               # position in the document's list of sections; -1 before the first
    text: str
    page: int | None = None
    keep_lines: bool = False   # line breaks matter (code, tables): when too long, divide between lines


@dataclass(frozen=True)
class ParsedPassage:
    section: str
    text: str
    page_start: int | None
    page_end: int | None


@dataclass(frozen=True)
class ParsedDocument:
    title: str
    passages: list[ParsedPassage]
    pages: int | None = None


def _split_sentences(text: str) -> list[str]:
    if len(text) <= MAX_CHARACTERS:
        return [text]
    parts, current = [], ""
    for sentence in re.split(r"(?<=[.;:!?])\s+", text):
        while len(sentence) > MAX_CHARACTERS:  # no sentence breaks
            cut = sentence.rfind(" ", 0, MAX_CHARACTERS)
            cut = cut if cut > MAX_CHARACTERS // 2 else MAX_CHARACTERS
            parts.append((current + " " + sentence[:cut]).strip() if current else sentence[:cut])
            current, sentence = "", sentence[cut:].lstrip()
        if current and len(current) + 1 + len(sentence) > MAX_CHARACTERS:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        parts.append(current)
    return parts


def _split_lines(text: str) -> list[str]:
    if len(text) <= MAX_CHARACTERS:
        return [text]
    parts, current = [], ""
    for line in text.split("\n"):
        for piece in _split_sentences(line):
            if current and len(current) + 1 + len(piece) > MAX_CHARACTERS:
                parts.append(current)
                current = piece
            else:
                current = f"{current}\n{piece}" if current else piece
    if current:
        parts.append(current)
    return parts


def divide(blocks: list[Block], sections: list[str]) -> list[ParsedPassage]:
    """Fill passages with consecutive blocks. A new section starts a new passage, unless the current one is still short.

    A passage made of several sections is labelled with the one that contributes most text.
    """
    passages: list[ParsedPassage] = []
    texts: list[str] = []
    weight: dict[int, int] = {}
    length, first_page, last_page, last_section = 0, None, None, None

    def finish():
        nonlocal texts, weight, length
        if texts:
            main = max(weight, key=lambda s: weight[s])
            passages.append(ParsedPassage(sections[main] if main >= 0 else "", "\n".join(texts), first_page, last_page))
        texts, weight, length = [], {}, 0

    for block in blocks:
        for piece in _split_lines(block.text) if block.keep_lines else _split_sentences(block.text):
            new_section = block.section != last_section
            if texts and (length + len(piece) + 1 > MAX_CHARACTERS or (new_section and length >= MIN_CHARACTERS)):
                finish()
            if not texts:
                first_page = block.page
            texts.append(piece)
            length += len(piece) + 1
            weight[block.section] = weight.get(block.section, 0) + len(piece)
            last_page, last_section = block.page, block.section
    finish()
    return passages
