"""Looking after a knowledge base with commands only, as a user does."""
import pytest
from helpers import FakeEmbedder

from knowledge_engine.interfaces import cli


@pytest.fixture
def kb(home, monkeypatch, capsys):
    monkeypatch.setenv("KB_HOME", str(home))
    monkeypatch.setattr(cli, "Embedder", FakeEmbedder)
    monkeypatch.setattr("knowledge_engine.retrieval.search.Embedder", FakeEmbedder)

    def run(*args):
        code = cli.main(list(args))
        out, err = capsys.readouterr()
        return code, out, err
    return run


def test_from_nothing_to_rollback(kb, home):
    code, out, _ = kb("create", "my-garden", "--description", "Gardening", "--alias", "Flowers")
    assert code == 0 and "kb sync my-garden" in out
    documents = home / "my-garden" / "documents"
    (documents / "roses.md").write_text("# Roses\n\nPrune roses in late winter so that they stay healthy.\n", encoding="utf-8")
    (documents / "notes.docx").write_bytes(b"x")

    code, out, _ = kb("sync", "--preview")
    assert code == 0 and "roses.md" in out and "Nothing was changed" in out and kb("status")[1].count("no index yet") == 1
    code, out, _ = kb("sync")
    assert code == 0 and "version 1: 1 documents" in out and "notes.docx" in out
    assert "up to date" in kb("sync")[1]
    assert "roses.md" in kb("search", "prune")[1]

    (documents / "roses.md").write_text("# Roses\n\nWater roses early in the morning, never at noon.\n", encoding="utf-8")
    assert "Changed (1)" in kb("sync")[1] and "Water" in kb("search", "roses")[1]
    code, out, _ = kb("rollback", "my-garden")
    assert code == 0 and "next sync" in out and "Prune" in kb("search", "roses")[1]
    assert kb("rollback", "my-garden", "--to", "2")[0] == 0 and "Water" in kb("search", "roses")[1]

    code, out, _ = kb("status", "my-garden")
    assert code == 0 and "<- live" in out and str(documents) in out
    assert "nothing to remove" in kb("cleanup", "--preview")[1] and kb("cleanup")[0] == 0
    assert kb("doctor")[0] == 0


def test_sources(kb, home, tmp_path):
    extra = tmp_path / "More Documents"
    extra.mkdir()
    (extra / "ferns.md").write_text("# Ferns\n\nFerns grow well in damp and dark corners.\n", encoding="utf-8")
    kb("create", "garden")
    assert "'more-documents'" in kb("add", "garden", str(extra))[1]
    kb("sync")
    assert "ferns.md" in kb("search", "ferns")[1]
    assert "untouched" in kb("remove", "garden", "more-documents")[1] and "ferns.md" in kb("search", "ferns")[1]
    code, _, err = kb("sync")  # removing a source is deliberate, so its documents go without a question
    assert code == 0 and (extra / "ferns.md").exists() and "No matching" in kb("search", "ferns")[1]


@pytest.mark.parametrize("args, message", [
    (["create", "Bad Name"], "cannot be used"), (["create", "garden"], "already exists"),
    (["add", "garden", "http://127.0.0.1/llms.txt"], "not a public address"), (["add", "garden", "C:/no/such/folder"], "not a folder"),
    (["remove", "garden", "nope"], "it has: documents"), (["rollback", "garden"], "no earlier version"),
    (["rollback", "garden", "--to", "9"], "not found"), (["sync", "nope"], "available: garden")])
def test_mistakes_are_explained(kb, args, message):
    kb("create", "garden")
    code, _, err = kb(*args)
    assert code == 1 and message in err


def test_missing_folder(kb, home):
    kb("create", "garden")
    (home / "garden" / "documents").rmdir()
    code, out, _ = kb("sync")
    assert code == 1 and "folder not found" in out


def test_stopping(kb, home, monkeypatch):
    kb("create", "garden")
    monkeypatch.setattr(cli, "run_sync", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt))
    code, _, err = kb("sync")
    assert code == 130 and "as it was" in err
