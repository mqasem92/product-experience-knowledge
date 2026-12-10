"""Search results as compact text for an assistant or a terminal."""
from __future__ import annotations

import math

from .search import Passage

_CHARACTERS_PER_TOKEN = 3.5  # cautious estimate for English technical prose
_MIN_ROOM = 200              # characters; below this a cut passage is not worth showing


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / _CHARACTERS_PER_TOKEN)


def format_passages(passages: list[Passage], max_tokens: int = 2500) -> str:
    """Source first, then text. Says so when results are left out to stay within `max_tokens`."""
    if not passages:
        return "No matching passages found."
    parts, used = [], 0
    for i, p in enumerate(passages):
        head = " | ".join(x for x in (f"[{i + 1}] {p.citation}", p.section, f"ref={p.reference}") if x)
        body = p.text
        if used + estimate_tokens(head) + estimate_tokens(body) + 1 > max_tokens:
            room = int((max_tokens - used - estimate_tokens(head) - 1) * _CHARACTERS_PER_TOKEN)
            if room < _MIN_ROOM:
                parts.append(f"({len(passages) - i} more not shown: the limit is {max_tokens} tokens)")
                break
            body = body[:room].rsplit(" ", 1)[0] + " …"
        parts.append(f"{head}\n{body}")
        used += estimate_tokens(head) + estimate_tokens(body) + 1
    return "\n\n".join(parts)
