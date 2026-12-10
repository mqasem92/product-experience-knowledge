import sqlite3

from helpers import FakeEmbedder, make_kb

from knowledge_engine.lifecycle import health
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase


def check(kb):
    return health.check(kb.folder, FakeEmbedder(), thorough=True)


def alter(kb, sql):
    con = sqlite3.connect(kb.versions.current().index)
    con.execute(sql)
    con.commit()
    con.close()


def test_healthy(home):
    s = check(make_kb(home))
    assert s.problems == [] and (s.version, s.documents, s.passages) == (1, 2, 5) and s.synced_at.startswith("2026-01-02")


def test_new(home):
    s = check(KnowledgeBase.create(home, "new", "New"))
    assert s.problems == [] and s.notes == ["no index yet"]


def test_finds_altered_content(home):
    kb = make_kb(home)
    alter(kb, "DELETE FROM vectors WHERE passage_id = 1")
    problems = check(kb).problems
    assert any("without a vector" in p for p in problems) and any("altered" in p for p in problems)


def test_wrong_model_and_format(home):
    kb = make_kb(home)
    alter(kb, "UPDATE meta SET value = 'x' WHERE key = 'model_fingerprint'")
    assert any("another embedding model" in p for p in check(kb).problems)
    alter(kb, "UPDATE meta SET value = '9' WHERE key = 'schema_version'")
    assert any("format 9" in p for p in check(kb).problems)


def test_one_damaged_knowledge_base_does_not_hide_the_others(home):
    make_kb(home, "good")
    make_kb(home, "bad-index").versions.current().index.write_bytes(b"junk" * 1000)
    (make_kb(home, "bad-config").folder / "kb.json").write_text("{", encoding="utf-8")
    (make_kb(home, "bad-pointer").folder / "current.json").write_text("?", encoding="utf-8")
    result = {s.id: bool(s.problems) for s in health.all_statuses(home, FakeEmbedder(), thorough=True)}
    assert result == {"bad-config": True, "bad-index": True, "bad-pointer": True, "good": False}


def test_missing_source_folder_is_only_a_note(home):
    kb = make_kb(home)
    kb.sources = [{"id": "docs", "type": "folder", "path": "documents"}]
    kb.save()
    s = check(kb)
    assert s.problems == [] and "folder not found" in s.notes[0]
