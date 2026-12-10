"""How often search finds the right passage, on a knowledge base's own questions (evaluation.jsonl).

One JSON object per line. A result is right if it comes from any expected document and, when pages are given, overlaps
them. No expected document means the knowledge base cannot answer it, and should say so:
{"question": "...", "type": "concept", "expect": [{"document": "guide.pdf", "pages": [12, 13]}]}
"""
from __future__ import annotations

import json
import statistics
import time
from dataclasses import dataclass
from pathlib import Path

from ..errors import KnowledgeError
from ..indexing.references import without_release
from ..retrieval.search import MODES, Passage, Searcher

TOP = 10


@dataclass(frozen=True)
class Question:
    text: str
    expect: list[dict]
    type: str = ""

    def matches(self, p: Passage) -> bool:
        return any(_same_guide(p.document, e["document"]) and (
            "pages" not in e or (p.page_start is not None and p.page_start <= e["pages"][1] and p.page_end >= e["pages"][0]))
            for e in self.expect)


def _same_guide(name: str, expected: str) -> bool:
    """Also another release of it, so that the questions stay valid when a guide is replaced by its next edition."""
    return name == expected or (release_free := without_release(expected)) is not None and without_release(name) == release_free


def load_questions(path: Path) -> list[Question]:
    if not path.is_file():
        raise KnowledgeError(f"there are no test questions ({path})")
    questions = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                d = json.loads(line)
                questions.append(Question(d["question"], d["expect"], d.get("type", "")))
            except (json.JSONDecodeError, KeyError, TypeError) as e:
                raise KnowledgeError(f"{path} line {n} is not a valid question: {e!r}") from e
    if not questions:
        raise KnowledgeError(f"there are no test questions ({path})")
    return questions


def run(searcher: Searcher, questions: list[Question], modes: tuple[str, ...] = MODES) -> dict:
    """{mode: {"hit@1", "hit@5", "hit@10", "mrr", "median_ms", "missed": [question, ...]}}"""
    searcher.search("warm up")
    questions = [q for q in questions if q.expect]
    if not questions:
        raise KnowledgeError("no test question has an expected document")
    results = {}
    for mode in modes:
        ranks, times = [], []
        for q in questions:
            start = time.perf_counter()
            found = searcher.search(q.text, k=TOP, mode=mode)
            times.append((time.perf_counter() - start) * 1000)
            ranks.append(next((i for i, p in enumerate(found, 1) if q.matches(p)), None))
        n = len(questions)
        results[mode] = {
            **{f"hit@{k}": sum(1 for r in ranks if r and r <= k) / n for k in (1, 5, 10)},
            "mrr": sum(1 / r for r in ranks if r) / n,
            "median_ms": statistics.median(times),
            "missed": [q.text for q, r in zip(questions, ranks) if r is None or r > 5]}
    return results


def warnings(searcher: Searcher, questions: list[Question]) -> dict:
    """How well "low relevance" is told: {"warned": [...], "not_warned": [...], "wrongly_warned": [...]}"""
    result: dict[str, list[str]] = {"warned": [], "not_warned": [], "wrongly_warned": []}
    for q in questions:
        low = searcher.find(q.text).low_relevance
        if not q.expect:
            result["warned" if low else "not_warned"].append(q.text)
        elif low:
            result["wrongly_warned"].append(q.text)
    return result
