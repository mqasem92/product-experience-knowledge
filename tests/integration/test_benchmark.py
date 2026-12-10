import pytest
from helpers import FakeEmbedder, make_kb

from knowledge_engine.errors import KnowledgeError
from knowledge_engine.evaluation import benchmark
from knowledge_engine.retrieval.search import Searcher


def test_measures(home):
    kb = make_kb(home)
    kb.questions.write_text(
        '{"question": "dry shed", "expect": [{"document": "tools.pdf", "pages": [2, 2]}]}\n\n'
        '{"question": "dry shed", "expect": [{"document": "tools.pdf"}]}\n'
        '{"question": "dry shed", "expect": [{"document": "tools.pdf", "pages": [9, 9]}]}\n', encoding="utf-8")
    s = Searcher(kb, FakeEmbedder())
    r = benchmark.run(s, benchmark.load_questions(kb.questions))["keyword"]
    s.close()
    assert r["hit@1"] == pytest.approx(2 / 3) and len(r["missed"]) == 1


@pytest.mark.parametrize("content", ["", "not json", '{"question": "x"}', "[1]"])
def test_bad_questions_are_explained(tmp_path, content):
    (tmp_path / "q.jsonl").write_text(content, encoding="utf-8")
    with pytest.raises(KnowledgeError, match="question"):
        benchmark.load_questions(tmp_path / "q.jsonl")
