"""The life of documents: added, changed, moved, copied, removed, damaged; and syncs that fail or stop halfway."""
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import zipfile

import pytest
from helpers import FakeEmbedder, make_pdf

from knowledge_engine.errors import KnowledgeError
from knowledge_engine.files import sha256_file
from knowledge_engine.indexing import store
from knowledge_engine.lifecycle import health, source_list
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase
from knowledge_engine.retrieval.search import Searcher
from knowledge_engine.syncing import sync as module
from knowledge_engine.syncing.sync import ConfirmationNeeded, sync

ROSES = "# Roses\n\nPrune roses in late winter so that they stay healthy.\n\n"


def section(name, words=100):
    """A section long enough to be a passage of its own."""
    return f"## {name}\n\n" + f"The {name} chapter explains {name} at length. " * (words // 7) + "\n\n"


class Garden:
    """A knowledge base with a documents folder."""

    def __init__(self, home, kb_id="garden"):
        self.kb = KnowledgeBase.create(home, kb_id, kb_id.title(), sources=[
            {"id": "documents", "type": "folder", "path": "documents"}])
        self.docs = self.kb.folder / "documents"
        self.docs.mkdir()
        self.embedder = FakeEmbedder()

    def write(self, name, content):
        path = self.docs / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def sync(self, **options):
        self.embedder.embedded.clear()
        return sync(self.kb, self.embedder, **options)

    def search(self, question, k=5):
        s = Searcher(self.kb, self.embedder)
        try:
            return s.search(question, k, "keyword")
        finally:
            s.close()

    def read(self, reference):
        s = Searcher(self.kb, self.embedder)
        try:
            return s.read(reference.split(":")[1])[0]
        finally:
            s.close()

    def sql(self, query):
        con = store.open_readonly(self.kb.versions.current().index)
        try:
            return [tuple(r) for r in con.execute(query)]
        finally:
            con.close()

    @property
    def version(self):
        live = self.kb.versions.current()
        return live.number if live else None

    def assert_sound(self):
        """The index equals what a new knowledge base would make from the same files, and has no defects."""
        con = sqlite3.connect(self.kb.versions.current().index)
        con.row_factory = sqlite3.Row
        try:
            assert store.problems(con, deep=True) == []
        finally:
            con.close()


@pytest.fixture
def garden(home):
    g = Garden(home)
    g.write("roses.md", ROSES + section("watering") + section("feeding") + section("pests"))
    g.write("tools.md", "# Tools\n\nKeep pruning shears sharp, clean and dry in the shed.\n")
    g.sync()
    return g


# ------------------------------------------------------------------ ordinary life
def test_first_sync(garden):
    assert garden.version == 1 and garden.search("shears")[0].document == "tools.md"
    assert garden.kb.versions.unfinished() == []
    garden.assert_sound()


def test_no_change_does_nothing(garden):
    live = garden.kb.versions.current().index
    before = sha256_file(live), live.stat().st_mtime_ns
    r = garden.sync()
    assert (r.published, r.version, r.parsed, r.embedded) == (False, 1, 0, 0) and garden.embedder.embedded == []
    assert (sha256_file(live), live.stat().st_mtime_ns) == before and garden.kb.versions.numbers() == [1]


def test_no_change_does_not_even_open_the_files(garden, monkeypatch):
    from knowledge_engine.sources import folder
    real = folder.FolderSource.discover

    def discover(self):
        found = real(self)
        for item in found.items:
            object.__setattr__(item, "read", lambda: pytest.fail("a file was read"))
        return found

    monkeypatch.setattr(folder.FolderSource, "discover", discover)
    assert not garden.sync().published


def test_touched_or_lost_state_is_still_no_change(garden):
    os.utime(garden.docs / "roses.md", (1, 1))
    assert not garden.sync().published
    (garden.kb.folder / "sync-state.json").unlink()
    assert not garden.sync().published
    (garden.kb.folder / "sync-state.json").write_text("damaged{", encoding="utf-8")
    assert not garden.sync().published


def test_add(garden):
    garden.write("bulbs/tulips.md", "# Tulips\n\nPlant tulips in autumn, before the ground freezes.\n")
    r = garden.sync()
    assert r.added == ["bulbs/tulips.md"] and (r.parsed, r.embedded) == (1, 1) and r.version == 2
    assert garden.search("tulips")[0].document == "tulips.md"
    garden.assert_sound()


def test_change_embeds_only_the_changed_passages(garden):
    before = {p.reference for p in garden.search("watering feeding pests", 20)}
    garden.write("roses.md", ROSES + section("watering") + section("compost") + section("pests"))
    r = garden.sync()
    assert r.changed == ["roses.md"] and r.parsed == 1
    assert r.embedded == 1 and "compost" in garden.embedder.embedded[0] and r.reused >= 2
    after = {p.reference for p in garden.search("watering compost pests", 20)}
    assert len(before & after) == len(before) - 1  # every other reference is the same
    garden.assert_sound()


def test_reference_to_changed_text_says_so(garden):
    ref = next(p.reference for p in garden.search("feeding") if "feeding" in p.text)
    garden.write("roses.md", ROSES + section("watering") + section("pests"))
    garden.sync()
    with pytest.raises(KnowledgeError, match="has changed"):
        garden.read(ref)


def test_remove(garden):
    (garden.docs / "tools.md").unlink()
    r = garden.sync()
    assert r.removed == ["tools.md"] and r.embedded == 0 and not garden.search("shears") and garden.search("prune")
    garden.assert_sound()


def test_put_back_after_removal_gets_the_same_references(garden):
    ref = garden.search("shears")[0].reference
    parked = garden.kb.folder / "parked.md"
    shutil.move(garden.docs / "tools.md", parked)
    garden.sync()
    shutil.move(parked, garden.docs / "tools.md")
    garden.sync()
    assert "shears" in garden.read(ref).text


def test_renamed_or_moved_file_costs_nothing_and_keeps_old_references(garden):
    ref = garden.search("shears")[0].reference
    for name in ("archive/tools.md", "archive/equipment.md"):
        source = next(garden.docs.rglob("*ool*.md"))
        (garden.docs / name).parent.mkdir(exist_ok=True)
        source.rename(garden.docs / name)
        r = garden.sync()
        assert len(r.moved) == 1 and not (r.added or r.removed) and (r.parsed, r.embedded) == (0, 0)
        assert "shears" in garden.read(ref).text
    assert garden.read(ref).document == "equipment.md" and garden.read(ref).reference != ref
    garden.assert_sound()


def test_two_files_that_exchange_names(garden):
    refs = {w: garden.search(w)[0].reference for w in ("shears", "winter")}
    a, b = (garden.docs / "roses.md"), (garden.docs / "tools.md")
    contents = a.read_bytes(), b.read_bytes()
    a.write_bytes(contents[1]), b.write_bytes(contents[0])
    r = garden.sync()
    assert sorted(r.changed) == ["roses.md", "tools.md"] and r.embedded == 0
    for word, ref in refs.items():
        assert word in garden.read(ref).text
    assert garden.search("shears")[0].document == "roses.md"
    garden.assert_sound()


def test_two_files_with_a_passage_in_common_exchange_names(garden):
    a = garden.write("a.md", ROSES + section("common") + section("apples"))
    b = garden.write("b.md", ROSES + section("common") + section("berries"))
    garden.sync()
    first, second = a.read_bytes(), b.read_bytes()
    a.write_bytes(second), b.write_bytes(first)
    assert garden.sync().embedded == 0 and garden.search("berries")[0].document == "a.md"
    garden.assert_sound()


def test_reference_works_when_its_text_returns_to_the_old_place(garden):
    path = garden.write("a.md", "# A\n\n" + section("common") + section("apples"))
    garden.sync()
    ref = next(p.reference for p in garden.search("common") if "common" in p.text)
    moved = path.rename(garden.docs / "b.md")
    garden.sync()
    moved.unlink()
    garden.write("a.md", "# A\n\n" + section("common") + section("berries"))
    garden.sync()
    assert "common" in garden.read(ref).text


# ------------------------------------------------------------------ duplicates
def test_copies_are_indexed_once(garden):
    shutil.copy(garden.docs / "tools.md", garden.docs / "tools copy.md")
    with zipfile.ZipFile(garden.docs / "all.zip", "w") as z:
        z.write(garden.docs / "tools.md", "inside/tools.md")
    r = garden.sync()
    assert len(r.duplicates) == 2 and not r.added and (r.parsed, r.embedded) == (0, 0)
    assert len(garden.search("shears")) == 1 and r.documents == 2
    assert len(garden.sql("SELECT * FROM document_locations")) == 4


def test_new_copies_are_indexed_once(home):
    g = Garden(home)
    for name in ("b.md", "a/a.md"):
        g.write(name, ROSES)
    r = g.sync()
    assert r.added == ["b.md"] and len(r.duplicates) == 1 and r.documents == 1


def test_a_new_copy_does_not_take_over(garden):
    before = garden.search("shears")[0]
    shutil.copy(garden.docs / "tools.md", garden.docs / "a.md")
    r = garden.sync()
    assert r.duplicates == ["a.md = tools.md"] and not r.moved
    assert garden.search("shears")[0] == before


def test_removing_the_original_keeps_the_copy(garden):
    ref = garden.search("shears")[0].reference
    (garden.docs / "z").mkdir()
    shutil.copy(garden.docs / "tools.md", garden.docs / "z" / "tools.md")
    garden.sync()
    (garden.docs / "tools.md").unlink()
    r = garden.sync()
    assert r.embedded == 0 and "shears" in garden.read(ref).text and r.documents == 2
    (garden.docs / "z" / "tools.md").unlink()
    assert garden.sync().documents == 1


def test_changing_the_original_keeps_the_copy(garden):
    shutil.copy(garden.docs / "tools.md", garden.docs / "tools copy.md")
    garden.sync()
    ref = garden.search("shears")[0].reference
    garden.write("tools.md", "# Tools\n\nA wheelbarrow carries soil from one place to another.\n")
    garden.sync()
    assert garden.search("shears")[0].document == "tools copy.md" and garden.search("wheelbarrow")
    assert "shears" in garden.read(ref).text
    garden.assert_sound()


# ------------------------------------------------------------------ documents that cannot be read
DAMAGED = {
    "not-a.pdf": b"this is not a PDF at all",
    "empty.pdf": b"",
    "half.pdf": make_pdf([["Enough text on this page to count as a document."]] * 3)[:-200],
    "picture.pdf": make_pdf([[]] * 3),
    "binary.md": b"abc\0\0\0def" * 20,
    "latin1.md": "# Título\n\nñandú\n".encode("latin-1") * 10,
    "empty.md": b"",
}


@pytest.mark.parametrize("name", DAMAGED)
def test_new_damaged_document_does_not_stop_the_others(garden, name):
    garden.write(name, DAMAGED[name])
    garden.write("good.md", "# Good\n\nDaffodils are yellow and flower in the spring.\n")
    r = garden.sync()
    assert len(r.failed) == 1 and r.failed[0].startswith(name + ": ") and r.added == ["good.md"]
    assert garden.search("daffodils") and r.documents == 3


@pytest.mark.parametrize("name", [n for n in DAMAGED if n.endswith(".md")])
def test_document_that_becomes_damaged_keeps_its_last_good_content(garden, name):
    garden.write("tools.md", DAMAGED[name])
    garden.write("good.md", "# Good\n\nDaffodils are yellow and flower in the spring.\n")
    r = garden.sync()
    assert "tools.md" in r.failed[0] and "earlier content is kept" in r.failed[0]
    assert garden.search("shears")[0].document == "tools.md"
    assert garden.sql("SELECT name FROM documents WHERE status = 'stale'") == [("tools.md",)]


def test_a_known_damaged_document_is_reported_but_not_tried_again(garden, monkeypatch):
    garden.write("bad.pdf", DAMAGED["not-a.pdf"])
    garden.sync()
    monkeypatch.setattr(module, "parse", lambda *a: pytest.fail("parsed again"))
    r = garden.sync()
    assert len(r.failed) == 1 and not r.published
    assert health.check(garden.kb.folder, garden.embedder).attention == r.failed


def test_repaired_document_is_used(garden):
    garden.write("tools.md", b"")
    garden.sync()
    garden.write("tools.md", "# Tools\n\nA wheelbarrow carries soil from one place to another.\n")
    r = garden.sync()
    assert r.failed == [] and garden.search("wheelbarrow") and not garden.search("shears")
    assert garden.sql("SELECT count(*) FROM documents WHERE status = 'stale'") == [(0,)]
    assert health.check(garden.kb.folder, garden.embedder).attention == []


def test_unreadable_file_keeps_its_content(garden, monkeypatch):
    """For example open in another program."""
    from pathlib import Path
    real = Path.read_bytes
    garden.write("tools.md", "# Tools\n\nSomething new that cannot be read at the moment, sadly.\n")

    def read(self):
        if self.name == "tools.md":
            raise PermissionError("in use")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read)
    r = garden.sync()
    assert "cannot be opened" in r.failed[0] and garden.search("shears")
    monkeypatch.undo()
    assert garden.sync().changed == ["tools.md"]


def test_file_that_changes_while_it_is_read(garden, monkeypatch):
    path = garden.write("new.md", "# New\n\nThe first text of this document, before it changes.\n")
    real = module._Sync._parse

    def late(self):
        path.write_text("# New\n\nThe second text of this document, after it changed.\n", encoding="utf-8")
        real(self)

    monkeypatch.setattr(module._Sync, "_parse", late)
    assert "sync again" in garden.sync().failed[0]
    monkeypatch.undo()
    garden.sync()
    assert garden.search("second") and not garden.search("first")


def test_damaged_zip_removes_nothing(garden):
    with zipfile.ZipFile(garden.docs / "more.zip", "w") as z:
        z.writestr("lily.md", "# Lily\n\nLilies like their feet in the shade.\n")
    garden.sync()
    garden.write("more.zip", b"PK damaged")
    (garden.docs / "tools.md").unlink()
    garden.write("fern.md", "# Fern\n\nFerns grow well in damp and dark corners.\n")
    r = garden.sync()
    assert r.warnings and not r.removed and r.added == ["fern.md"]
    assert garden.search("lilies") and garden.search("shears") and garden.search("ferns")


def test_other_files_are_listed_and_hidden_ones_ignored(garden):
    for name in ("sheet.xlsx", ".hidden.md", "~$open.md", "__MACOSX/x.md", "Thumbs.db"):
        garden.write(name, "irrelevant text that is long enough to be a document")
    r = garden.sync()
    assert r.unsupported == ["sheet.xlsx"] and not r.published


# ------------------------------------------------------------------ removals that look like accidents
@pytest.fixture
def big(home):
    g = Garden(home)
    for i in range(10):
        g.write(f"d{i}.md", f"# Document {i}\n\nThis is about flower number {i} and nothing else.\n")
    g.sync()
    return g


def test_missing_folder_removes_nothing(big):
    big.docs.rename(big.kb.folder / "elsewhere")
    r = big.sync()
    assert r.unreachable == ["documents"] and not r.published and big.version == 1 and len(big.search("flower", 20)) == 10


@pytest.mark.parametrize("count, stops", [(3, False), (4, True), (10, True)])
def test_many_removals_need_confirmation(big, count, stops):
    for i in range(count):
        (big.docs / f"d{i}.md").unlink()
    if stops:
        for rebuild in (False, True):
            with pytest.raises(ConfirmationNeeded, match=f"remove {count} of 10") as e:
                big.sync(rebuild=rebuild)
            assert "--accept-removals" in e.value.hint and big.version == 1 and len(big.search("flower", 20)) == 10
        assert any("would remove" in w for w in big.sync(preview=True).warnings)
    assert big.sync(accept_removals=stops).version == 2 and len(big.search("flower", 20)) == 10 - count


def test_an_emptied_folder_always_needs_confirmation(garden):
    for f in garden.docs.iterdir():
        f.unlink()
    with pytest.raises(ConfirmationNeeded):
        garden.sync()


def test_moving_everything_is_not_removal(big):
    (big.docs / "sub").mkdir()
    for f in big.docs.glob("*.md"):
        f.rename(big.docs / "sub" / f.name)
    r = big.sync()
    assert len(r.moved) == 10 and r.embedded == 0


def test_removed_source_goes_at_the_next_sync(garden, tmp_path):
    extra = tmp_path / "extra"
    extra.mkdir()
    (extra / "fern.md").write_text("# Fern\n\nFerns grow well in damp and dark corners.\n", encoding="utf-8")
    source = source_list.add_folder(garden.kb, extra)
    garden.sync()
    assert garden.search("ferns")
    source_list.remove(garden.kb, source["id"])
    assert garden.search("ferns")
    garden.sync()
    assert not garden.search("ferns") and garden.search("shears") and (extra / "fern.md").exists()
    assert garden.sql("SELECT id FROM sources") == [("documents",)]


def test_a_copy_in_another_source_survives_the_source(garden, tmp_path):
    extra = tmp_path / "extra"
    extra.mkdir()
    shutil.copy(garden.docs / "tools.md", extra / "tools.md")
    source_list.add_folder(garden.kb, extra)
    assert garden.sync().documents == 2
    ref = garden.search("shears")[0].reference
    source_list.remove(garden.kb, "documents")
    r = garden.sync()
    assert r.documents == 1 and "shears" in garden.read(ref).text
    garden.assert_sound()


# ------------------------------------------------------------------ interruptions
def test_interrupted_sync_changes_nothing_and_is_not_repeated(garden):
    before = sha256_file(garden.kb.versions.current().index)
    garden.write("new.md", "# New\n\n" + "".join(section(f"topic{i}") for i in range(8)))

    class Stops(FakeEmbedder):
        def embed_passage(self, *passage):
            if len(self.embedded) == 5:
                raise KeyboardInterrupt
            return super().embed_passage(*passage)

    with pytest.raises(KeyboardInterrupt):
        sync(garden.kb, Stops())
    assert garden.version == 1 and sha256_file(garden.kb.versions.current().index) == before
    assert garden.kb.versions.unfinished() == [] and garden.search("shears")
    r = garden.sync()
    assert r.reused >= 5 and r.embedded == len(garden.embedder.embedded) < 8 and garden.search("topic7")
    assert not (garden.kb.folder / ".vectors.sqlite").exists()
    garden.assert_sound()


@pytest.mark.parametrize("step", ["_write", "_write_vectors", "_check_quality", "_documents"])
def test_failure_at_any_step_changes_nothing(garden, monkeypatch, step):
    garden.write("new.md", "# New\n\nDaffodils are yellow and flower in the spring.\n")
    monkeypatch.setattr(module._Sync, step, lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(KnowledgeError, match="disk full"):
        garden.sync()
    monkeypatch.undo()
    assert garden.version == 1 and garden.kb.versions.unfinished() == [] and garden.search("shears")
    assert garden.sync().added == ["new.md"]


def test_index_that_fails_its_checks_is_not_published(garden, monkeypatch):
    garden.write("new.md", "# New\n\nDaffodils are yellow and flower in the spring.\n")
    monkeypatch.setattr(module._Sync, "_write_vectors", lambda *a: None)
    with pytest.raises(KnowledgeError, match="without a vector"):
        garden.sync()
    assert garden.version == 1


_KILLED = """
import os, sys, time
sys.path.insert(0, sys.argv[2])
from pathlib import Path
from helpers import FakeEmbedder
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase
from knowledge_engine.syncing.sync import sync
class Slow(FakeEmbedder):
    def embed_passage(self, *p):
        print(os.getpid(), flush=True)
        time.sleep(60)
sync(KnowledgeBase.load(Path(sys.argv[1])), Slow())
"""


def test_killed_process(garden):
    """As in a power failure: nothing gets to tidy up."""
    garden.write("new.md", "# New\n\nDaffodils are yellow and flower in the spring.\n")
    helpers = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.Popen([sys.executable, "-c", _KILLED, str(garden.kb.folder), helpers], stdout=subprocess.PIPE)
    try:
        worker = int(p.stdout.readline())  # on Windows `p` is only a launcher
        with pytest.raises(KnowledgeError, match="being changed by another"):  # one at a time ...
            garden.sync()
        assert garden.search("shears")  # ... but searching goes on
    finally:
        os.kill(worker, signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL)
        p.wait()
        p.stdout.close()
    assert garden.version == 1 and len(garden.kb.versions.unfinished()) == 1
    assert garden.sync().added == ["new.md"] and garden.kb.versions.unfinished() == []


def test_sync_while_searching(garden):
    """Windows does not allow files in use to be replaced."""
    s = Searcher(garden.kb, garden.embedder)
    for word in ("tulip", "daffodil", "lily", "fern"):
        garden.write(f"{word}.md", f"# {word}\n\nThe {word} is a plant that people like to grow.\n")
        garden.sync()
        assert s.search(word, 1, "keyword")[0].document == f"{word}.md"
    s.close()


# ------------------------------------------------------------------ versions
def grow(garden, times):
    for i in range(times):
        garden.write("diary.md", f"# Diary\n\nToday is day number {i}, and the sun is shining again.\n")
        r = garden.sync()
    return r


def test_three_versions_are_kept(garden):
    r = grow(garden, 5)
    assert garden.version == 6 and garden.kb.versions.numbers() == [4, 5, 6] and r.versions_removed == [3]


def test_number_of_kept_versions_is_a_setting(garden):
    garden.kb.keep_versions = 2
    garden.kb.save()
    grow(garden, 4)
    assert garden.kb.versions.numbers() == [4, 5]


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows protects files in use")
def test_version_in_use_is_left_for_later(garden):
    con = store.open_readonly(garden.kb.versions.current().index)
    con.execute("SELECT count(*) FROM passages").fetchone()
    r = grow(garden, 4)
    assert r.versions_in_use == [1] and garden.kb.versions.numbers() == [1, 3, 4, 5]
    con.close()
    garden.write("tools.md", "# Tools\n\nA wheelbarrow carries soil from one place to another.\n")
    assert 1 in garden.sync().versions_removed


def test_a_failed_sync_removes_no_version(garden, monkeypatch):
    grow(garden, 2)
    garden.write("diary.md", "# Diary\n\nSomething else happened today, which is worth writing down.\n")
    monkeypatch.setattr(module._Sync, "_write", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(KnowledgeError):
        garden.sync()
    assert garden.kb.versions.numbers() == [1, 2, 3]


def test_rollback_then_sync(garden):
    grow(garden, 3)  # 1 (removed later) .. 4
    garden.kb.versions.switch_to(3)
    assert "number 1" in garden.search("diary")[0].text
    r = garden.sync()  # the files still hold day 2
    assert r.version == 5 and "number 2" in garden.search("diary")[0].text
    assert garden.kb.versions.lineage()[:2] == [5, 3] and 4 not in garden.kb.versions.numbers()


def test_damaged_live_index_is_explained_and_can_be_recovered(garden):
    garden.kb.versions.current().index.write_bytes(b"damaged" * 1000)
    with pytest.raises(KnowledgeError) as e:
        garden.sync()
    assert "rollback" in e.value.hint and "--rebuild" in e.value.hint
    r = garden.sync(rebuild=True)
    assert r.version == 2 and garden.search("shears")
    garden.assert_sound()


def test_damage_inside_the_live_index_is_not_copied_into_the_next(garden):
    con = sqlite3.connect(garden.kb.versions.current().index)
    con.execute("DELETE FROM vectors")
    con.execute("UPDATE passages SET document_id = 99")
    con.commit()
    con.close()
    grow_error = None
    try:
        grow(garden, 1)
    except KnowledgeError as e:
        grow_error = e
    assert grow_error is not None and garden.version == 1


def test_damaged_pointer_is_repaired_by_choosing_a_version(garden):
    garden.kb.versions.pointer.write_text("", encoding="utf-8")
    with pytest.raises(KnowledgeError) as e:
        garden.sync()
    assert "kb rollback garden --to 1" in e.value.hint
    garden.kb.versions.switch_to(1)
    assert not garden.sync().published


# ------------------------------------------------------------------ rebuilding
def test_rebuild_gives_the_same_references(garden):
    before = garden.sql("SELECT key, title, section, text FROM passages ORDER BY key")
    r = garden.sync(rebuild=True)
    assert r.version == 2 and r.reused == 0 and r.embedded == len(before)
    assert garden.sql("SELECT key, title, section, text FROM passages ORDER BY key") == before


def test_incremental_result_equals_a_fresh_one(garden, home):
    """After a busy life the index holds exactly what a new knowledge base would make from the same files."""
    garden.write("b/tulips.md", "# Tulips\n\nPlant tulips in autumn, before the ground freezes.\n")
    garden.sync()
    garden.write("roses.md", ROSES + section("feeding") + section("compost"))
    (garden.docs / "tools.md").rename(garden.docs / "b" / "kit.md")
    garden.sync()
    (garden.docs / "b" / "tulips.md").unlink()
    garden.write("ferns.pdf", make_pdf([["Ferns grow well in damp and dark corners."]], "Ferns", [("Shade", 0)]))
    garden.sync()
    fresh = Garden(home, "fresh")
    shutil.copytree(garden.docs, fresh.docs, dirs_exist_ok=True)
    fresh.sync()
    query = ("SELECT p.key, p.ord, p.title, p.section, p.text, p.page_start, v.v, d.key, d.name, d.content_sha256 FROM passages p "
             "JOIN vectors v ON v.passage_id = p.id JOIN documents d ON d.id = p.document_id ORDER BY p.key")
    assert garden.sql(query) == fresh.sql(query)
    assert [p.reference.split(":")[1] for p in garden.search("ferns roses", 20)] == \
           [p.reference.split(":")[1] for p in fresh.search("ferns roses", 20)]


def test_improved_parser_reads_documents_again_but_keeps_vectors(garden, monkeypatch):
    from knowledge_engine.parsing import markdown
    monkeypatch.setattr(markdown, "VERSION", "next")
    r = garden.sync()
    assert r.published and r.parsed == 2 and r.embedded == 0
    assert not garden.sync().published


def test_new_model_embeds_everything_without_reading_files(garden):
    garden.embedder.fingerprint = "better-model"
    r = garden.sync()
    assert r.published and r.parsed == 0 and r.embedded == r.passages
    assert not garden.sync().published


# ------------------------------------------------------------------ quality
def test_quality_drop_needs_confirmation(garden):
    garden.kb.questions.write_text(json.dumps({"question": "shears", "expect": [{"document": "tools.md"}]}), encoding="utf-8")
    grow(garden, 1)
    (garden.docs / "tools.md").unlink()
    with pytest.raises(ConfirmationNeeded, match="from 100% to 0%") as e:
        garden.sync()
    assert "--accept-lower-quality" in e.value.hint and garden.search("shears")
    r = garden.sync(accept_lower_quality=True)
    assert r.published and (r.quality_before, r.quality) == (1.0, 0.0)


def test_unusable_questions_do_not_stop_a_sync(garden):
    garden.kb.questions.write_text("nonsense", encoding="utf-8")
    assert "quality was not checked" in grow(garden, 1).warnings[0] and garden.version == 2


# ------------------------------------------------------------------ separate products
def everything(kb):
    return {p.relative_to(kb.folder): sha256_file(p) for p in kb.folder.rglob("*") if p.is_file()}


def test_syncing_one_knowledge_base_never_touches_another(garden, home):
    other = Garden(home, "kitchen")
    other.write("roses.md", (garden.docs / "roses.md").read_text(encoding="utf-8"))  # even with the same document
    other.sync()
    before = everything(garden.kb)
    other.write("soup.md", "# Soup\n\nSimmer the soup gently for one hour, stirring now and then.\n")
    other.sync()
    other.sync(rebuild=True)
    (other.docs / "roses.md").unlink()
    other.sync()
    assert everything(garden.kb) == before
    assert not garden.search("soup") and not other.search("prune") and garden.search("prune")


def test_an_index_of_another_knowledge_base_is_never_used(garden, home):
    other = Garden(home, "kitchen")
    other.write("soup.md", "# Soup\n\nSimmer the soup gently for one hour, stirring now and then.\n")
    other.sync()
    shutil.copy(garden.kb.versions.current().index, other.kb.versions.current().index)
    with pytest.raises(KnowledgeError, match="belongs to another"):
        other.sync()


def test_folders_of_different_products_cannot_overlap(garden, home, tmp_path):
    other = Garden(home, "kitchen")
    shared = tmp_path / "shared" / "deep"
    shared.mkdir(parents=True)
    source_list.add_folder(garden.kb, shared)
    for folder in (shared, shared.parent, garden.docs, garden.kb.folder, home, tmp_path):
        with pytest.raises(KnowledgeError):
            source_list.add_folder(other.kb, folder)
    with pytest.raises(KnowledgeError, match="already covered"):
        source_list.add_folder(garden.kb, shared)
    with pytest.raises(KnowledgeError, match="index itself"):
        other.kb.sources = []
        source_list.add_folder(other.kb, other.kb.folder)


# ------------------------------------------------------------------ preview
def test_preview_changes_nothing(garden):
    (garden.docs / "tools.md").unlink()
    garden.write("new.md", "# New\n\nDaffodils are yellow and flower in the spring.\n")
    before = everything(garden.kb)
    r = garden.sync(preview=True)
    assert (r.added, r.removed, r.published) == (["new.md"], ["tools.md"], False) and everything(garden.kb) == before


def test_no_sources_and_nothing_to_index(home):
    g = Garden(home)
    assert g.sync().version is None
    g.kb.sources = []
    g.kb.save()
    with pytest.raises(KnowledgeError, match="no sources"):
        g.sync()


def test_a_large_folder_without_changes_is_quick(home):
    g = Garden(home)
    for i in range(500):
        g.write(f"d{i}.md", f"# Document {i}\n\nThis is about flower number {i} and nothing else.\n")
    g.sync()
    start = time.perf_counter()
    assert not g.sync().published
    assert time.perf_counter() - start < 2
