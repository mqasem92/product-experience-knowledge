"""Every knowledge base here that has test questions must answer them well."""
import pytest

from knowledge_engine.evaluation import benchmark
from knowledge_engine.lifecycle import knowledge_base
from knowledge_engine.retrieval.search import Searcher

pytestmark = pytest.mark.acceptance
GROUPED = {"informatica"}  # limits per group of questions, in its own acceptance test


@pytest.mark.parametrize("kb_id", knowledge_base.ids())
def test_search_quality(kb_id):
    if kb_id in GROUPED:
        pytest.skip(f"{kb_id} has limits per group of questions in its own acceptance test")
    kb = knowledge_base.get(kb_id)
    if kb.versions.current() is None or not kb.questions.is_file():
        pytest.skip(f"{kb_id} has no index or no test questions here")
    searcher = Searcher(kb)
    try:
        questions = benchmark.load_questions(kb.questions)
        assert benchmark.run(searcher, questions, ("hybrid",))["hybrid"]["hit@5"] >= 0.85
        wrong = benchmark.warnings(searcher, questions)["wrongly_warned"]
        # not 5%: similarities differ a little between processors, and a few questions are near the cutoff
        assert len(wrong) <= 0.1 * sum(1 for q in questions if q.expect)
    finally:
        searcher.close()
