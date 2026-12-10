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


def test_quality_and_relevance_warnings(searcher):
    questions = benchmark.load_questions(searcher.kb.questions)
    assert benchmark.run(searcher, questions, ("hybrid",))["hybrid"]["hit@5"] >= 0.91
    warned = benchmark.warnings(searcher, questions)
    answerable = sum(1 for q in questions if q.expect)
    assert len(warned["wrongly_warned"]) <= 0.05 * answerable
    assert len(warned["warned"]) >= 0.8 * (len(questions) - answerable)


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
