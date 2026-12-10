import sqlite3

import numpy as np
import pytest
from docrag.index import SCHEMA as OLD_SCHEMA

from knowledge_engine import migration
from knowledge_engine.errors import KnowledgeError
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase
from knowledge_engine.retrieval.search import Searcher


@pytest.fixture
def old(tmp_path):
    path = tmp_path / "old.sqlite"
    con = sqlite3.connect(path)
    con.executescript(OLD_SCHEMA)
    con.executemany("INSERT INTO meta VALUES (?, ?)", [("schema_version", "1"), ("generation", "2"), ("model_fingerprint", "abc")])
    con.execute("INSERT INTO documents VALUES (4, 'sha', 'Title', 'a.pdf', 'x/a.pdf', 'x', 3, 3, '2026-01-01')")
    con.executemany("INSERT INTO files VALUES (?, 4, ?, 'sig')", [("x/a.pdf", "x"), ("y/z.zip!/a.pdf", "y")])
    for i, text in enumerate(["alpha", "same", "same"]):
        con.execute("INSERT INTO chunks VALUES (?, 4, ?, 'Title', 'Sec', 1, 1, ?)", (70 + i, i, text))
        con.execute("INSERT INTO vectors VALUES (?, ?)", (70 + i, np.ones(384, np.float16).tobytes()))
    con.commit()
    con.close()
    return path


@pytest.fixture
def kb(home):
    return KnowledgeBase.create(home, "kb", "KB", sources=[{"id": "guides", "type": "folder", "path": "d"}])


def test_converts_and_keeps_old_references_working(old, kb):
    before = old.read_bytes()
    assert migration.convert(old, kb, "guides", 3).number == 3
    assert old.read_bytes() == before
    mapping = migration.reference_map(kb.versions.current().index)
    assert list(mapping) == ["70", "71", "72"] and len(set(mapping.values())) == 3
    s = Searcher(kb)
    assert s.read("70")[0].text == "alpha" and s.read("70")[0].reference == mapping["70"]
    assert s.search("alpha", collection="y", mode="keyword")  # found through either location
    s.close()


def test_runs_once(old, kb):
    migration.convert(old, kb, "guides", 3)
    with pytest.raises(KnowledgeError, match="already has an index"):
        migration.convert(old, kb, "guides", 4)


def test_publishes_nothing_if_the_copy_differs(old, kb, monkeypatch):
    real = migration._copy

    def faulty(a, b, source):
        real(a, b, source)
        b.execute("UPDATE passages SET section = 'changed' WHERE id = 71")

    monkeypatch.setattr(migration, "_copy", faulty)
    with pytest.raises(KnowledgeError, match="passages differ"):
        migration.convert(old, kb, "guides", 3)
    assert kb.versions.current() is None and kb.versions.unfinished() == []
