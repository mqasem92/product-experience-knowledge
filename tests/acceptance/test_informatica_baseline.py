"""The Informatica knowledge base must keep behaving like the index it was converted from."""
import hashlib
import json
import platform
import statistics
import time
from pathlib import Path

import pytest

from knowledge_engine.evaluation import benchmark
from knowledge_engine.lifecycle import knowledge_base
from knowledge_engine.parsing import parse
from knowledge_engine.retrieval.library import Library
from knowledge_engine.retrieval.search import Searcher
from knowledge_engine.sources import open_source

pytestmark = pytest.mark.acceptance
BASELINE = Path(__file__).with_name("informatica-baseline.json")  # the first engine's results, with passage numbers
CONVERTED = 3  # the version that was converted; later ones are expected to differ from the baseline


@pytest.fixture(scope="module")
def kb():
    if "informatica" not in knowledge_base.ids():
        pytest.skip("no Informatica knowledge base here")
    kb = knowledge_base.get("informatica")
    if kb.versions.current() is None:
        pytest.skip("Informatica has no index here")
    return kb


@pytest.fixture(scope="module")
def searcher(kb):
    s = Searcher(kb)
    yield s
    s.close()


@pytest.fixture(scope="module")
def mapping(kb):
    return json.loads((kb.folder / "passage-id-map.json").read_text(encoding="utf-8"))


def test_same_results_as_the_frozen_baseline(searcher, mapping):
    """Frozen on Windows x64. Other processors give slightly different vectors, so only keyword order is compared there."""
    if searcher.version != CONVERTED:
        pytest.skip(f"version {CONVERTED} is not live")
    rankings = json.loads(BASELINE.read_text(encoding="utf-8"))["rankings"]
    frozen_here = platform.system() == "Windows" and platform.machine() == "AMD64"
    compared = 0
    for mode, lists in rankings.items():
        if mode == "keyword" or frozen_here:
            for q, ids in lists.items():
                assert [mapping[str(i)] for i in ids] == [p.reference for p in searcher.search(q, k=10, mode=mode)], (mode, q)
                compared += 1
    assert compared == (237 if frozen_here else 79)


def test_every_old_passage_number_still_works(searcher, mapping):
    if searcher.version != CONVERTED:
        pytest.skip(f"version {CONVERTED} is not live")
    assert len(mapping) == len(set(mapping.values())) == 9474
    for number, reference in mapping.items():
        assert searcher.read(number)[0].reference == reference == searcher.read(reference.split(":")[1])[0].reference


def test_new_parser_gives_the_same_passages(searcher):
    """So that a guide that is read again keeps its references."""
    con = searcher._index.con
    documents = {r["content_sha256"]: r["id"] for r in con.execute("SELECT id, content_sha256 FROM documents")}
    for source in searcher.kb.sources:
        if not searcher.kb.source_path(source).is_dir():
            pytest.skip("the documents are not on this computer")
        for item in open_source(source, searcher.kb.folder).discover().items:
            data = item.read()
            document_id = documents.pop(hashlib.sha256(data).hexdigest(), None)
            if document_id is not None:
                d = parse(data, item.name, item.media_type, searcher.kb.parsing)
                rows = con.execute("SELECT title, section, text, page_start, page_end FROM passages "
                                   "WHERE document_id = ? ORDER BY ord", (document_id,))
                assert [(d.title, p.section, p.text, p.page_start, p.page_end) for p in d.passages] == \
                       [tuple(r) for r in rows], item.location


# Acceptance limits per group of test questions (`area` in evaluation.jsonl). Consumers read the top 5 passages, so
# answerable groups are judged on top 5. Why each limit is what it is: docs/DEVELOPMENT.md, "Informatica acceptance limits".
NEW_AREAS = {"application-integration", "api-center", "b2b", "powercenter-modernization", "connectors", "data-quality",
             "data-profiling", "data-validation", "business-360", "catalog"}
TOP5 = {  # group: (areas, minimum share in the top 5)
    "original": ({"original"}, 0.91),
    "new areas": (NEW_AREAS, 0.80),
    "two products, one search": ({"cross-service", "cross-vendor"}, 0.60),
    "parts of multi-search questions": ({"multi-search"}, 0.70),
}
WARNED = {"off-topic": 0.90, "near-miss": 0.40}  # share of unanswerable questions that get the "low relevance" hint
WRONGLY_WARNED = 0.02  # of all answerable questions


def _grouped_questions(kb):
    rows = [json.loads(line) for line in kb.questions.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [(r.get("area", "original"), benchmark.Question(r["question"], r["expect"], r.get("type", ""))) for r in rows]


def test_quality_and_relevance_warnings(searcher):
    questions = _grouped_questions(searcher.kb)
    known = set().union(*(areas for areas, _ in TOP5.values())) | set(WARNED)
    assert {area for area, _ in questions} <= known, "a test question has an unknown area"
    for name, (areas, minimum) in TOP5.items():
        group = [q for area, q in questions if area in areas and q.expect]
        assert group, name
        hit5 = benchmark.run(searcher, group, ("hybrid",))["hybrid"]["hit@5"]
        assert hit5 >= minimum, f"{name}: {hit5:.0%} in the top 5, at least {minimum:.0%} needed"
    for area, minimum in WARNED.items():
        group = [q for a, q in questions if a == area]
        warned = len(benchmark.warnings(searcher, group)["warned"])
        assert warned >= minimum * len(group), f"{area}: warned about {warned} of {len(group)}"
    answerable = [q for _, q in questions if q.expect]
    wrong = benchmark.warnings(searcher, answerable)["wrongly_warned"]
    assert len(wrong) <= WRONGLY_WARNED * len(answerable), wrong


def test_speed(kb):
    """Generous: it must also pass on a busy computer."""
    library = Library()
    questions = [q.text for q in benchmark.load_questions(kb.questions)][:40]
    library.search([kb], "warm up")
    times = []
    for q in questions:
        start = time.perf_counter()
        library.search(library.choose(q, ["informatica"]), q)
        times.append((time.perf_counter() - start) * 1000)
    library.close()
    assert statistics.median(times) < 60
