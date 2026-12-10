"""Search results as compact text for an assistant or a terminal."""
from __future__ import annotations

import math

from .library import Result
from .search import Passage

_CHARACTERS_PER_TOKEN = 3.5  # cautious estimate for English technical prose
_MIN_ROOM = 200              # characters; below this a cut passage is not worth showing


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / _CHARACTERS_PER_TOKEN)


def format_results(results: list[Result], max_tokens: int = 0) -> str:
    """Every knowledge base under its own heading, with a fair share of the space.

    `max_tokens` 0: 2500, and 1500 for each further knowledge base.
    """
    left = max_tokens or 2500 + 1500 * (len(results) - 1)
    parts, first = [], 1
    for i, r in enumerate(results):
        lines = [f"## {r.title}" + (f" ({r.id}, version {r.found.version})" if r.found else f" ({r.id})")]
        if r.found is None:
            lines.append(f"Could not be searched: {r.error}")
        else:
            if r.found.low_relevance:
                lines.append("Low relevance: the documentation may not cover this question.")
            lines.append(format_passages(r.found.passages, left // (len(results) - i), first))
            first += len(r.found.passages)
        parts.append("\n".join(lines))
        left = max(0, left - estimate_tokens(parts[-1]))
    return "\n\n".join(parts)


def format_passages(passages: list[Passage], max_tokens: int = 2500, first: int = 1) -> str:
    """Source first, then text. Says so when results are left out to stay within `max_tokens`."""
    if not passages:
        return "No matching passages found."
    parts, used = [], 0
    for i, p in enumerate(passages):
        head = " | ".join(x for x in (f"[{first + i}] {p.citation}", p.section, f"ref={p.reference}") if x)
        body = p.text
        if used + estimate_tokens(head) + estimate_tokens(body) + 1 > max_tokens:
            room = int((max_tokens - used - estimate_tokens(head) - 1) * _CHARACTERS_PER_TOKEN)
            if room < _MIN_ROOM and i == 0:
                room = _MIN_ROOM  # at least a taste of the best one
            if room < _MIN_ROOM:
                parts.append(f"({len(passages) - i} more not shown: the limit is {max_tokens} tokens)")
                break
            body = body[:room].rsplit(" ", 1)[0] + " …"
        parts.append(f"{head}\n{body}")
        used += estimate_tokens(head) + estimate_tokens(body) + 1
    return "\n\n".join(parts)
