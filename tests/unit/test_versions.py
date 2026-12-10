import sqlite3

import pytest

from knowledge_engine.errors import KnowledgeError
from knowledge_engine.lifecycle import versions
from knowledge_engine.lifecycle.versions import VersionStore


def publish(store, number=None):
    with store.candidate() as folder:
        (folder / "index.sqlite").write_bytes(b"data")
        return store.publish(folder, {"reason": "test"}, number)


@pytest.fixture
def store(tmp_path):
    return VersionStore(tmp_path / "kb")


def test_nothing_published_yet(store):
    assert store.current() is None and store.numbers() == []


def test_publish_goes_live_and_numbers_increase(store):
    assert [publish(store).number for _ in range(3)] == [1, 2, 3]
    assert store.current().number == 3 and store.numbers() == [1, 2, 3]
    assert store.current().info()["index_bytes"] == 4


def test_first_number_can_be_chosen(store):
    assert publish(store, number=3).number == 3
    assert publish(store).number == 4


def test_a_number_is_never_reused_even_after_going_back(store):
    publish(store), publish(store)
    store.switch_to(1)
    assert store.current().number == 1
    assert publish(store).number == 3
    with pytest.raises(KnowledgeError, match="used before"):
        publish(store, number=2)


def test_failed_build_changes_nothing_and_leaves_nothing(store):
    publish(store)
    with pytest.raises(RuntimeError):
        with store.candidate() as folder:
            (folder / "index.sqlite").write_bytes(b"partial")
            raise RuntimeError("crash")
    assert store.current().number == 1 and store.unfinished() == []


def test_crash_between_publishing_and_going_live(store, monkeypatch):
    publish(store)
    real = versions.write_json

    def fails_on_pointer(path, data):
        if path == store.pointer:
            raise OSError("power cut")
        real(path, data)

    monkeypatch.setattr(versions, "write_json", fails_on_pointer)
    with pytest.raises(OSError):
        publish(store)
    monkeypatch.undo()
    assert store.current().number == 1       # still live
    assert publish(store).number == 3        # and the orphan's number is not reused


def test_going_live_while_the_old_index_is_open(store):
    """The proof of concept failed here on Windows."""
    def database(value):
        with store.candidate() as folder:
            con = sqlite3.connect(folder / "index.sqlite")
            con.execute("CREATE TABLE t(v)")
            con.execute("INSERT INTO t VALUES (?)", (value,))
            con.commit()
            con.close()
            store.publish(folder, {})

    database("old")
    reader = sqlite3.connect(store.current().index)
    assert reader.execute("SELECT v FROM t").fetchone() == ("old",)
    database("new")
    assert store.current().number == 2
    assert reader.execute("SELECT v FROM t").fetchone() == ("old",)  # the open reader is undisturbed
    reader.close()


@pytest.mark.parametrize("content", ["not json", "[]", '{"version": "3", "highest": 3}', "{}"])
def test_damaged_pointer_is_explained(store, content):
    publish(store)
    store.pointer.write_text(content, encoding="utf-8")
    with pytest.raises(KnowledgeError, match="damaged"):
        store.current()


def test_missing_version_is_explained(store):
    publish(store)
    with pytest.raises(KnowledgeError, match="version 7 is missing"):
        store.switch_to(7)


def test_leftovers_of_a_crash_are_listed(store):
    publish(store)
    (store.folder / ".candidate-abc").mkdir()
    assert len(store.unfinished()) == 1 and store.numbers() == [1]
