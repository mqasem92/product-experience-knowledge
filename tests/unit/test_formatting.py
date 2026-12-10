from knowledge_engine.retrieval.formatting import format_passages
from knowledge_engine.retrieval.search import Passage


def passage(n=0, text="Text.", **changes):
    return Passage(**{**dict(reference=f"kb:ref{n}", title="T", document="a.pdf", url=None, section="S", page_start=3,
                             page_end=4, anchor=None, text=text), **changes})


def test_citations():
    assert passage().citation == "a.pdf p.3-4"
    assert passage(page_end=3).citation == "a.pdf p.3"
    assert passage(page_start=None, page_end=None).citation == "a.pdf"
    assert passage(url="https://x.example/p", anchor="top").citation == "https://x.example/p#top"


def test_shows_source_and_reference():
    assert format_passages([passage()]) == "[1] a.pdf p.3-4 | S | ref=kb:ref0\nText."


def test_says_when_nothing_or_not_everything_is_shown():
    assert "No matching" in format_passages([])
    out = format_passages([passage(i, "word " * 200) for i in range(5)], max_tokens=700)
    assert len(out) / 3.5 < 760 and "more not shown" in out
