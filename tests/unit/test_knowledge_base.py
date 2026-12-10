import json

import pytest

from knowledge_engine.errors import KnowledgeError
from knowledge_engine.lifecycle import knowledge_base
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase


def test_create_and_load(home):
    made = KnowledgeBase.create(home, "my-product", "Prodüct", aliases=["MP"],
                                sources=[{"id": "docs", "type": "folder", "path": "documents"}])
    loaded = knowledge_base.get("my-product", home)
    assert loaded == made and loaded.id == "my-product"
    assert loaded.source_path(loaded.sources[0]) == (home / "my-product" / "documents").resolve()


def test_two_with_the_same_name_have_different_identities(tmp_path):
    a, b = (KnowledgeBase.create(tmp_path / x, "same", "Same") for x in "ab")
    assert a.uid != b.uid


@pytest.mark.parametrize("name", ["", "My-Product", "a b", "../x", "a--b", "-a", "a/b", "x" * 41, "é"])
def test_unusable_names(home, name):
    with pytest.raises(KnowledgeError, match="cannot be used"):
        KnowledgeBase.create(home, name, "T")


def test_never_overwrites(home):
    KnowledgeBase.create(home, "a", "A")
    with pytest.raises(KnowledgeError, match="already exists"):
        KnowledgeBase.create(home, "a", "B")


@pytest.mark.parametrize("change, message", [
    ({"format": "knowledge-base/2"}, "format"), ({"id": "other"}, "does not match"), ({"id": "Bad Id"}, "lowercase"),
    ({"uid": ""}, "uid is missing"), ({"title": None}, "title is missing"), ({"sources": [{"type": "folder"}]}, "needs an id"),
    ({"sources": "x"}, "needs an id"), ({"sources": [{"id": "a", "type": "t"}] * 2}, "same id")])
def test_invalid_configuration_is_explained(home, change, message):
    kb = KnowledgeBase.create(home, "a", "A")
    path = kb.folder / "kb.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), **change}), encoding="utf-8")
    with pytest.raises(KnowledgeError, match=message):
        KnowledgeBase.load(kb.folder)


def test_unknown_name_lists_what_exists(home):
    KnowledgeBase.create(home, "a", "A")
    with pytest.raises(KnowledgeError) as e:
        knowledge_base.get("b", home)
    assert "available: a" in e.value.hint


def test_no_home_folder(tmp_path):
    assert knowledge_base.ids(tmp_path / "none") == []
