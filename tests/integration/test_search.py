import pytest
from helpers import GARDEN, FakeEmbedder, make_kb, publish

from knowledge_engine.errors import KnowledgeError
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase
from knowledge_engine.retrieval.search import MODES, Searcher, has_identifier, keyword_query


@pytest.fixture
def searcher(home):
    s = Searcher(make_kb(home), FakeEmbedder())
    yield s
    s.close()


@pytest.mark.parametrize("mode", MODES)
def test_finds_the_right_passage(searcher, mode):
    assert "Water roses early" in searcher.search("water roses early morning", mode=mode)[0].text


def test_results_carry_their_source(searcher):
    p = searcher.search("dry shed", k=1, mode="keyword")[0]
    assert (p.document, p.citation, p.section) == ("tools.pdf", "tools.pdf p.2", "Part 2")
    assert p.reference.startswith("garden:")


def test_filters(searcher):
    assert {p.document for p in searcher.search("prune shears roses", document="TOOLS")} == {"tools.pdf"}
    assert searcher.search("prune", collection="shelf") and not searcher.search("prune", collection="attic")
    assert not searcher.search("prune", document="t_ols")  # '_' is literal, not a wildcard


def test_names_with_underscores(searcher):
    assert "ROSE_FOOD_XL" in searcher.search("ROSE_FOOD_XL", k=1, mode="keyword")[0].text
    assert keyword_query("what is ROSE_FOOD_XL") == '"rose_food_xl" OR "rose" OR "food" OR "xl"'


@pytest.mark.parametrize("question", ["", "???", "the of and", '"quoted" AND (NEAR) *', "日本語", "a" * 5000])
def test_any_question_is_safe(searcher, question):
    for mode in MODES:
        searcher.search(question, mode=mode)


def test_wrong_use_is_explained(searcher):
    with pytest.raises(KnowledgeError, match="unknown search mode"):
        searcher.search("x", mode="magic")
    with pytest.raises(KnowledgeError, match="at least 1"):
        searcher.search("x", k=0)


def test_more_results_than_exist(searcher):
    assert len(searcher.search("roses", k=99, mode="semantic")) == 5


def test_identifiers():
    assert all(map(has_identifier, ["use FOO_BAR", "/api/v2", "camelCase", "ec2", "ABC-123"]))
    assert not has_identifier("how do I prune roses?")


def test_read_with_neighbors(searcher):
    ref = searcher.search("water roses", k=1, mode="keyword")[0].reference.split(":")[1]
    assert [p.text for p in searcher.read(ref)] == [GARDEN["roses.pdf"][1]]
    assert [p.text for p in searcher.read(ref, neighbors=1)] == GARDEN["roses.pdf"]


def test_references_survive_a_new_version_unless_the_text_changed(home):
    kb = make_kb(home)
    s = Searcher(kb, FakeEmbedder())
    kept, edited = (s.search(q, k=1, mode="keyword")[0].reference.split(":")[1] for q in ("morning", "winter"))
    publish(kb, {"new.pdf": ["Something else."], "roses.pdf": ["Prune roses in autumn.", *GARDEN["roses.pdf"][1:]]})
    assert "morning" in s.read(kept)[0].text
    with pytest.raises(KnowledgeError, match="has changed") as e:
        s.read(edited)
    assert "roses.pdf" in e.value.hint
    with pytest.raises(KnowledgeError, match="no passage"):
        s.read("nonsense")
    s.close()


def test_open_searcher_follows_new_versions_and_rollback(home):
    kb = make_kb(home)
    s = Searcher(kb, FakeEmbedder())
    assert not s.search("tulips", mode="keyword")
    publish(kb, {**GARDEN, "tulips.pdf": ["Plant tulips in autumn."]})
    for mode in MODES:
        assert s.search("tulips", k=1, mode=mode)[0].document == "tulips.pdf"
    kb.versions.switch_to(1)
    assert not s.search("tulips", mode="keyword") and s.version == 1
    s.close()


def test_open_searcher_keeps_working_when_the_new_version_is_bad(home, capsys):
    kb = make_kb(home)
    s = Searcher(kb, FakeEmbedder())
    with kb.versions.candidate() as folder:
        (folder / "index.sqlite").write_bytes(b"not a database at all" * 100)
        kb.versions.publish(folder, {})
    assert s.search("roses", mode="keyword") and s.search("roses", mode="keyword")
    assert capsys.readouterr().err.count("cannot be used") == 1
    kb.versions.pointer.write_text("garbage", encoding="utf-8")
    assert s.search("roses", mode="keyword")
    s.close()


def test_refuses_another_knowledge_bases_index(home):
    kb, other = make_kb(home, "one"), make_kb(home, "two")
    kb.versions.current().index.write_bytes(other.versions.current().index.read_bytes())
    with pytest.raises(KnowledgeError, match="belongs to another"):
        Searcher(kb, FakeEmbedder())


def test_same_name_is_not_enough(home):
    kb = make_kb(home)
    kb.uid = "someone-else"
    with pytest.raises(KnowledgeError, match="belongs to another"):
        Searcher(kb, FakeEmbedder())


def test_wrong_model_blocks_meaning_but_not_keywords(home):
    class Other(FakeEmbedder):
        fingerprint = "other-model"

    s = Searcher(make_kb(home), Other())
    assert s.search("roses", mode="keyword")
    with pytest.raises(KnowledgeError, match="another embedding model"):
        s.search("roses", mode="semantic")
    s.close()


def test_empty_index_and_no_index(home):
    empty = Searcher(make_kb(home, "empty", {}), FakeEmbedder())
    assert all(empty.search("x", mode=m) == [] for m in MODES)
    empty.close()
    with pytest.raises(KnowledgeError, match="no index yet"):
        Searcher(KnowledgeBase.create(home, "new", "New"), FakeEmbedder())
