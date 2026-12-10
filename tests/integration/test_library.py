"""Choosing between knowledge bases, searching several, and keeping them apart."""
import sqlite3

import pytest
from helpers import FakeEmbedder, make_kb, publish

from knowledge_engine.errors import KnowledgeError
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase
from knowledge_engine.retrieval.formatting import estimate_tokens, format_results
from knowledge_engine.retrieval.library import ChoiceNeeded, Library

KITCHEN = {"soup.pdf": ["Simmer the soup gently for one hour.", "Add salt to the soup at the end."]}


@pytest.fixture
def library(home):
    garden = make_kb(home, "garden")
    garden.title, garden.aliases, garden.description = "Green Garden", ["GG", "Garden Cloud"], "Plants and tools"
    garden.save()
    make_kb(home, "kitchen", KITCHEN)
    lib = Library(FakeEmbedder(), home)
    yield lib
    lib.close()


def chosen(library, question, requested=()):
    return [kb.id for kb in library.choose(question, list(requested))]


# ------------------------------------------------------------------ choosing
@pytest.mark.parametrize("requested, expected", [
    (["kitchen"], ["kitchen"]), (["garden", "kitchen"], ["garden", "kitchen"]), (["Green Garden"], ["garden"]),
    (["gg"], ["garden"]), (["GG", "garden", "Garden Cloud"], ["garden"])])
def test_the_requested_ones(library, requested, expected):
    assert chosen(library, "how do I cook soup", requested) == expected


@pytest.mark.parametrize("question, expected", [
    ("how do I prune in Garden Cloud?", ["garden"]), ("gg pruning", ["garden"]), ("in the KITCHEN, add salt", ["kitchen"]),
    ("move soup from Kitchen to Green Garden", ["garden", "kitchen"])])
def test_the_ones_the_question_names(library, question, expected):
    assert chosen(library, question) == expected


@pytest.mark.parametrize("question", ["how do I add salt?", "prune roses", "eggs", "gardening", "kitchens", ""])
def test_never_a_guess(library, question):
    """Even if the words occur in only one of them."""
    with pytest.raises(ChoiceNeeded, match="Nothing was searched") as e:
        library.choose(question)
    assert "garden (Plants and tools)" in e.value.hint and "kitchen" in e.value.hint


def test_unknown_name(library):
    with pytest.raises(ChoiceNeeded, match="no knowledge base 'cellar'") as e:
        library.choose("garden", ["cellar"])
    assert "garden, kitchen" in e.value.hint


def test_ambiguous_name(library, home):
    for kb_id in ("kitchen", "garden"):
        kb = KnowledgeBase.load(home / kb_id)
        kb.aliases = ["Home"]
        kb.save()
    with pytest.raises(ChoiceNeeded, match="can mean: garden, kitchen"):
        library.choose("x", ["home"])


def test_at_most_four(library, home):
    for n in range(3):
        make_kb(home, f"extra-{n}")
    assert len(chosen(library, "x", ["garden", "kitchen", "extra-0", "extra-1"])) == 4
    with pytest.raises(ChoiceNeeded, match="at most 4"):
        library.choose("x", library.ids())


def test_the_only_one(home):
    make_kb(home, "garden")
    lib = Library(FakeEmbedder(), home)
    assert chosen(lib, "anything") == ["garden"]
    (make_kb(home, "broken").folder / "kb.json").write_text("{", encoding="utf-8")
    with pytest.raises(ChoiceNeeded):  # there is another, although it cannot be used at the moment
        lib.choose("anything")


def test_none(home):
    with pytest.raises(KnowledgeError, match="no knowledge bases"):
        Library(FakeEmbedder(), home).choose("x")


# ------------------------------------------------------------------ searching
def search(library, question, *names, **options):
    return library.search(library.choose(question, list(names)), question, **options)


def test_several_are_searched_separately(library):
    results = search(library, "roses soup", "garden", "kitchen", k=2, mode="keyword")
    for r, start in zip(results, ("garden:", "kitchen:")):
        assert r.found.passages and all(p.reference.startswith(start) for p in r.found.passages)
    text = format_results(results)
    assert text.index("## Green Garden (garden, version 1)") < text.index("## Kitchen (kitchen, version 1)")
    assert "[1]" in text and "[3]" in text  # numbered throughout


def test_nothing_leaks_between_them(library):
    for mode in ("hybrid", "keyword", "semantic"):
        assert all(p.reference.startswith("garden:") for r in search(library, "soup salt", "garden", mode=mode, k=15)
                   for p in r.found.passages)


def test_a_large_one_leaves_room_for_the_others(home):
    make_kb(home, "big", {f"{i}.pdf": ["soup " + "word " * 340] for i in range(10)})
    make_kb(home, "small", {"s.pdf": ["soup is short"]})
    lib = Library(FakeEmbedder(), home)
    for tokens in (0, 300, 1000, 5000):
        text = format_results(search(lib, "soup", "big", "small", k=10, mode="keyword"), tokens)
        assert "soup is short" in text and "## Big" in text
        assert estimate_tokens(text) < (tokens or 4000) * 1.1 + 150
    lib.close()


def test_one_that_fails_does_not_stop_the_others(library, home):
    library.ids()
    KnowledgeBase.load(home / "kitchen").versions.current().index.write_bytes(b"damaged" * 500)
    results = search(library, "roses", "garden", "kitchen", mode="keyword")
    assert results[0].found.passages and results[1].error
    assert "Could not be searched" in format_results(results)
    with pytest.raises(KnowledgeError):
        search(library, "soup", "kitchen", mode="keyword")


# ------------------------------------------------------------------ always up to date
def test_updates_are_there_at_once(library, home):
    assert not search(library, "tulips", "garden", mode="keyword")[0].found.passages
    kb = KnowledgeBase.load(home / "garden")
    publish(kb, {"tulips.pdf": ["Plant tulips in autumn."]})
    found = search(library, "tulips", "garden", mode="keyword")[0].found
    assert found.passages and found.version == 2
    kb.versions.switch_to(1)
    assert search(library, "tulips", "garden", mode="keyword")[0].found.version == 1


def test_a_new_knowledge_base_is_there_at_once(library, home):
    kb = KnowledgeBase.create(home, "cellar", "Cellar")
    with pytest.raises(KnowledgeError, match="no index yet"):
        search(library, "wine", "cellar")
    publish(kb, {"wine.pdf": ["Keep wine cool."]})
    assert search(library, "wine", "cellar", mode="keyword")[0].found.passages


def test_new_settings_apply_at_once(library, home):
    with pytest.raises(ChoiceNeeded):
        library.choose("ask the chef")
    kb = KnowledgeBase.load(home / "kitchen")
    kb.aliases = ["the chef"]
    kb.save()
    assert chosen(library, "ask the chef") == ["kitchen"]


def test_one_replaced_by_another_with_the_same_name(library, home):
    search(library, "soup", "kitchen", mode="keyword")
    library.close()
    (home / "kitchen").rename(home.parent / "old kitchen")
    make_kb(home, "kitchen", {"cake.pdf": ["Bake the cake."]})
    assert not search(library, "soup", "kitchen", mode="keyword")[0].found.passages
    assert search(library, "cake", "kitchen", mode="keyword")[0].found.passages


# ------------------------------------------------------------------ references
def test_reading_goes_to_the_right_one(library):
    p = search(library, "salt", "kitchen", mode="keyword", k=1)[0].found.passages[0]
    assert library.read(p.reference)[0].text == p.text
    with pytest.raises(KnowledgeError, match="no passage"):
        library.read(p.reference.replace("kitchen:", "garden:"))


def test_old_numbers(library, home):
    kb = KnowledgeBase.load(home / "garden")
    con = sqlite3.connect(kb.versions.current().index)
    con.execute("INSERT INTO reference_aliases SELECT '1926', key FROM passages WHERE id = 1")
    con.commit()
    con.close()
    assert library.read("garden:1926")[0].text.startswith("Prune roses")
    with pytest.raises(KnowledgeError) as e:  # which one?
        library.read("1926")
    assert "garden:1926" in e.value.hint
    (home / "kitchen").rename(home.parent / "gone")
    assert library.read("1926")[0].text.startswith("Prune roses")


# ------------------------------------------------------------------ low relevance
def test_low_relevance_is_told(library, home):
    kb = KnowledgeBase.load(home / "garden")
    kb.relevance_cutoff = 0.5
    kb.save()

    def low(question, **options):
        return search(library, question, "garden", **options)[0].found.low_relevance

    assert not low("prune roses in winter") and low("quantum chromodynamics lecture")
    assert not low("ROSE_FOOD_XL unrelated words of every other kind")  # the exact name is there
    assert not low("quantum", mode="keyword")                           # cannot be told
    assert "may not cover" in format_results(search(library, "quantum chromodynamics lecture", "garden"))
