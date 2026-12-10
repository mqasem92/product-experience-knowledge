"""Guides that are replaced by their next edition: renamed and edited at the same time."""
import pytest
from test_sync import Garden, section

from knowledge_engine.errors import KnowledgeError
from knowledge_engine.evaluation.benchmark import Question
from knowledge_engine.retrieval.search import Passage
from knowledge_engine.syncing.sync import ConfirmationNeeded

OCTOBER, JANUARY, APRIL = "Roses_October2026_en.md", "Roses_January2027_en.md", "Roses_2027April_en.md"
BODY = section("watering") + section("feeding") + section("pests")


@pytest.fixture
def garden(home):
    g = Garden(home)
    g.write(OCTOBER, "# Roses\n\n" + BODY)
    g.write("tools.md", section("tools"))
    g.sync()
    return g


def replace(g, old, new, content):
    (g.docs / old).unlink()
    g.write(new, content)


def references(g):
    return {p.reference: p.text for q in ("watering", "feeding", "pests") for p in g.search(q)}


def test_unchanged_passages_keep_their_references(garden):
    before = references(garden)
    edited = BODY.replace("explains pests at length", "explains beetles now")
    replace(garden, OCTOBER, JANUARY, "# Roses\n\n" + edited + section("pruning"))
    preview = garden.sync(preview=True)
    assert preview.replaced == [f"{OCTOBER} -> {JANUARY}"] and not (preview.added or preview.removed)
    r = garden.sync()
    assert r.replaced == preview.replaced and r.references_kept >= 2 and r.references_lost == 1
    kept = 0
    for ref, text in before.items():
        if "pests" in text:
            with pytest.raises(KnowledgeError, match="has changed") as e:
                garden.read(ref)
            assert JANUARY in e.value.hint
        else:
            p = garden.read(ref)
            assert p.text == text and p.document == JANUARY
            kept += 1
    assert kept >= 2
    garden.assert_sound()


def test_through_several_editions(garden):
    before = references(garden)
    garden_texts = {JANUARY: BODY + section("pruning"), APRIL: BODY + section("pruning") + section("mulching")}
    replace(garden, OCTOBER, JANUARY, "# Roses\n\n" + garden_texts[JANUARY])
    garden.sync()
    middle = references(garden)
    replace(garden, JANUARY, APRIL, "# Roses\n\n" + garden_texts[APRIL])
    garden.sync()
    for ref, text in {**before, **middle}.items():
        assert garden.read(ref).text == text and garden.read(ref).document == APRIL


def test_old_numbers_follow_too(garden):
    import sqlite3
    con = sqlite3.connect(garden.kb.versions.current().index)
    con.execute("INSERT INTO reference_aliases SELECT id, key FROM passages")
    con.commit()
    con.close()
    number, text = garden.sql("SELECT id, text FROM passages WHERE text LIKE '%feeding%'")[0]
    replace(garden, OCTOBER, JANUARY, "# Roses\n\n" + BODY + section("pruning"))
    garden.sync()
    p = garden.read(f"garden:{number}")
    assert p.text == text and p.document == JANUARY


def test_a_whole_new_release_needs_no_confirmation(home):
    g = Garden(home)
    for n in range(8):
        g.write(f"Guide{chr(65 + n)}_October2026.md", section(f"topic{n}"))
    g.sync()
    for n in range(8):
        replace(g, f"Guide{chr(65 + n)}_October2026.md", f"Guide{chr(65 + n)}_January2027.md", section(f"topic{n}") + section("news"))
    r = g.sync()
    assert len(r.replaced) == 8 and r.documents == 8 and not r.removed


def test_really_removing_still_needs_confirmation(home):
    g = Garden(home)
    for n in range(8):
        g.write(f"Guide{chr(65 + n)}_October2026.md", section(f"topic{n}"))
    g.sync()
    for n in range(8):
        replace(g, f"Guide{chr(65 + n)}_October2026.md", f"Other{chr(65 + n)}_January2027.md", section(f"new{n}"))
    with pytest.raises(ConfirmationNeeded):
        g.sync()


def test_both_editions_for_a_while(garden):
    before = references(garden)
    garden.write(JANUARY, "# Roses\n\n" + BODY + section("pruning"))
    r = garden.sync()
    assert r.added == [JANUARY] and not r.replaced
    assert all(garden.read(ref).text == text for ref, text in before.items())
    (garden.docs / OCTOBER).unlink()  # later
    r = garden.sync()
    assert r.replaced == [f"{OCTOBER} -> {JANUARY}"] and not r.removed
    assert all(garden.read(ref).text == text and garden.read(ref).document == JANUARY for ref, text in before.items())


def test_unclear_is_no_replacement(garden):
    (garden.docs / OCTOBER).unlink()
    garden.write(JANUARY, section("one"))
    garden.write(APRIL, section("two"))
    r = garden.sync()
    assert not r.replaced and len(r.added) == 2 and r.removed == [OCTOBER]


def test_same_guide_in_two_folders(home):
    g = Garden(home)
    for folder in ("a", "b"):
        g.write(f"{folder}/{OCTOBER}", "# Roses\n\n" + BODY)
    g.sync()
    before = references(g)
    for folder in ("a", "b"):
        replace(g, f"{folder}/{OCTOBER}", f"{folder}/{JANUARY}", "# Roses\n\n" + BODY + section("pruning"))
    r = g.sync()
    assert len(r.replaced) == 1 and r.documents == 1
    assert before and all(g.read(ref).text == text for ref, text in before.items())


def test_unreadable_next_edition_keeps_the_old_one(garden):
    before = references(garden)
    replace(garden, OCTOBER, JANUARY, b"\xff\xfe\x00 damaged \xff")
    for _ in range(2):
        r = garden.sync()
        assert any("is kept" in w for w in r.warnings) and any(JANUARY in f for f in r.failed) and not r.removed
        assert all(garden.read(ref).text == text for ref, text in before.items())
    garden.write(JANUARY, "# Roses\n\n" + BODY + section("pruning"))
    assert garden.sync().replaced
    assert all(garden.read(ref).document == JANUARY for ref in before)


def test_going_back_to_the_old_edition(garden):
    before = references(garden)
    replace(garden, OCTOBER, JANUARY, "# Roses\n\n" + BODY + section("pruning"))
    garden.sync()
    replace(garden, JANUARY, OCTOBER, "# Roses\n\n" + BODY)
    garden.sync()
    assert all(garden.read(ref).text == text and garden.read(ref).document == OCTOBER for ref, text in before.items())


def test_questions_stay_valid():
    q = Question("x", [{"document": OCTOBER, "pages": [3, 4]}])
    found = lambda name, page: Passage("r", "t", name, None, "s", page, page, None, "x", 1.0)  # noqa: E731
    assert q.matches(found(JANUARY, 3)) and q.matches(found(OCTOBER, 4))
    assert not q.matches(found(JANUARY, 9)) and not q.matches(found("Tulips_January2027_en.md", 3))
