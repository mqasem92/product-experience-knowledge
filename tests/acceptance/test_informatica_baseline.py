"""The converted Informatica knowledge base must behave exactly like the index it came from. Removed with the old engine."""
import json
import platform

import pytest

from knowledge_engine import settings
from knowledge_engine.lifecycle import knowledge_base
from knowledge_engine.retrieval.search import MODES, Searcher

pytestmark = pytest.mark.acceptance
PROJECT = settings.PROJECT
OLD_INDEX = PROJECT / "index" / "docrag.sqlite"
VERSION = 3  # the converted version; later versions are expected to differ


@pytest.fixture(scope="module")
def new():
    if "informatica" not in knowledge_base.ids():
        pytest.skip("no Informatica knowledge base here")
    kb = knowledge_base.get("informatica")
    live = kb.versions.current()
    if live is None or live.number != VERSION:
        pytest.skip(f"version {VERSION} is not live here")
    s = Searcher(kb)
    yield s
    s.close()


@pytest.fixture(scope="module")
def old():
    if not OLD_INDEX.is_file():
        pytest.skip("the old index is not here")
    from docrag.search import Engine
    e = Engine(OLD_INDEX)
    yield e
    e.con.close()


@pytest.fixture(scope="module")
def mapping(new):
    return json.loads((new.kb.folder / "passage-id-map.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def questions():
    lines = (PROJECT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["q"] for line in lines if line.strip()]


def same(old_hits, new_hits, mapping):
    assert [mapping[str(h.chunk_id)] for h in old_hits] == [p.reference for p in new_hits]
    for h, p in zip(old_hits, new_hits):
        assert (h.score, h.filename, h.section, h.page_start, h.page_end, h.text, h.title) == \
               (p.score, p.document, p.section, p.page_start, p.page_end, p.text, p.title)


@pytest.mark.parametrize("mode", MODES)
def test_same_results_as_the_old_engine(old, new, mapping, questions, mode):
    assert len(questions) == 79
    for q in questions:
        same(old.search(q, k=10, mode=mode), new.search(q, k=10, mode=mode), mapping)


@pytest.mark.parametrize("filters", [{"collection": "Master Data"}, {"collection": "marketplace"}, {"document": "C360"},
                                     {"document": "Taskflows"}, {"collection": "Integration", "document": "Mappings"},
                                     {"collection": "nothing"}])
def test_same_filtered_results(old, new, mapping, questions, filters):
    for q in questions[:15]:
        same(old.search(q, k=10, **filters), new.search(q, k=10, **filters), mapping)


def test_same_results_as_the_frozen_baseline(new, mapping):
    """Frozen on Windows x64. Other processors give slightly different vectors, so only keyword order is compared there."""
    base = json.loads((PROJECT / "eval" / "baseline" / "informatica-g2.json").read_text(encoding="utf-8"))
    frozen_here = platform.system() == "Windows" and platform.machine() == "AMD64"
    for mode, lists in base["rankings"].items():
        if mode == "keyword" or frozen_here:
            for q, ids in lists.items():
                assert [mapping[str(i)] for i in ids] == [p.reference for p in new.search(q, k=10, mode=mode)], (mode, q)


def test_every_old_passage_number_still_works(old, new, mapping):
    texts = {str(r[0]): r[1] for r in old.con.execute("SELECT id, text FROM chunks")}
    assert len(mapping) == len(texts) == len(set(mapping.values())) == 9474 and set(mapping) == set(texts)
    for number, text in texts.items():
        p = new.read(number)[0]
        assert p.text == text and p.reference == mapping[number]
        assert new.read(mapping[number].split(":")[1])[0].text == text


def test_new_parser_gives_the_same_passages(new):
    """So that a guide that is read again keeps its references."""
    import hashlib

    from knowledge_engine.parsing import parse
    from knowledge_engine.sources import open_source
    con = new._index.con
    documents = {r["content_sha256"]: r["id"] for r in con.execute("SELECT id, content_sha256 FROM documents")}
    for source in new.kb.sources:
        for item in open_source(source, new.kb.folder).discover().items:
            data = item.read()
            document_id = documents.pop(hashlib.sha256(data).hexdigest(), None)
            if document_id is not None:
                d = parse(data, item.name, item.media_type, new.kb.parsing)
                assert [(d.title, p.section, p.text, p.page_start, p.page_end) for p in d.passages] == [tuple(r) for r in con.execute(
                    "SELECT title, section, text, page_start, page_end FROM passages WHERE document_id = ? ORDER BY ord",
                    (document_id,))], item.location
