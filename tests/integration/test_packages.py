"""Packages: export on one computer, install on another, update, go back; and everything that must be refused."""
import hashlib
import json
import os
import shutil
import sqlite3
import zipfile

import pytest
from helpers import GARDEN, FakeEmbedder, make_kb, publish

from knowledge_engine.errors import KnowledgeError
from knowledge_engine.interfaces import cli
from knowledge_engine.lifecycle import health, knowledge_base, packages, source_list, versions
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase
from knowledge_engine.retrieval.library import Library
from knowledge_engine.syncing.sync import sync

EMBEDDER = FakeEmbedder()
MORE = {**GARDEN, "tulips.pdf": ["Plant tulips in autumn."]}


@pytest.fixture
def author(home):
    kb = make_kb(home)
    kb.title, kb.aliases, kb.relevance_cutoff = "Green Garden", ["GG"], 0.5
    kb.description = "Plants – “quoted” 日本語"
    kb.sources = [{"id": "docs", "type": "folder", "path": "documents"}]
    kb.save()
    return kb


@pytest.fixture
def away(tmp_path):
    return tmp_path / "other computer" / "knowledge bases"


@pytest.fixture
def out(tmp_path):
    return tmp_path / "packages"


def export(kb, out):
    return packages.export(kb, out, EMBEDDER)


def install(package, away):
    return packages.install(package, away, EMBEDDER)


def live(away, kb_id="garden"):
    return knowledge_base.get(kb_id, away).versions.current().number


def texts(away, question, kb_id="garden"):
    library = Library(EMBEDDER, away)
    try:
        return [p.text for r in library.search(library.choose(question, [kb_id]), question, mode="keyword") for p in r.found.passages]
    finally:
        library.close()


def rewrite(package, change=lambda manifest: None, index=lambda data: data, extra=None, omit=()):
    """Another package like this one, with consistent checksums."""
    with zipfile.ZipFile(package) as z:
        manifest, data = json.loads(z.read("manifest.json")), index(z.read("index.sqlite"))
    manifest["files"]["index.sqlite"] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    change(manifest)
    made = package.with_name("changed.kb.zip")
    with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in {"manifest.json": json.dumps(manifest), "index.sqlite": data, **(extra or {})}.items():
            if name not in omit:
                z.writestr(name, content)
    return made


def edit_index(tmp_path, *statements):
    def edit(data):
        path = tmp_path / "edit.sqlite"
        path.write_bytes(data)
        con = sqlite3.connect(path)
        for s in statements:
            con.execute(s)
        con.commit()
        con.close()
        return path.read_bytes()
    return edit


# ------------------------------------------------------------------ the normal life
def test_install_on_another_computer(author, away, out):
    package = export(author, out)
    assert package.name == "garden-v1.kb.zip"
    r = install(package, away)
    assert (r.id, r.version, r.previous, r.changed) == ("garden", 1, None, True)
    kb = knowledge_base.get("garden", away)
    assert (kb.uid, kb.title, kb.aliases, kb.relevance_cutoff, kb.description) == (
        author.uid, "Green Garden", ["GG"], 0.5, "Plants – “quoted” 日本語")
    assert kb.installed and not kb.sources
    assert health.check(kb.folder, EMBEDDER, thorough=True).problems == []
    assert kb.versions.current().index.read_bytes() == author.versions.current().index.read_bytes()
    assert texts(away, "dry shed") == ["Store tools in a dry shed."]


def test_references_are_the_same_everywhere(author, home, away, out):
    install(export(author, out), away)
    here, there = Library(EMBEDDER, home), Library(EMBEDDER, away)
    for p in here.search(here.choose("roses"), "roses shears tools", mode="keyword", k=10)[0].found.passages:
        assert there.read(p.reference)[0].text == p.text
    here.close(), there.close()


def test_update_rollback_and_forward(author, away, out):
    first = export(author, out)
    install(first, away)
    publish(author, MORE)
    second = export(author, out)
    r = install(second, away)
    assert (r.version, r.previous, r.changed) == (2, 1, True) and texts(away, "tulips")
    assert not install(second, away).changed  # again: nothing to do
    kb = knowledge_base.get("garden", away)
    kb.versions.switch_to(1)
    assert not texts(away, "tulips")
    assert install(second, away).version == 2 and texts(away, "tulips")  # forward again
    shutil.rmtree(kb.versions.folder / "1")
    with pytest.raises(KnowledgeError) as e:
        install(first, away)
    assert "older than what you have (version 2)" in str(e.value) and "kb rollback" in e.value.hint


def test_updates_follow_new_names(author, away, out):
    install(export(author, out), away)
    author.title, author.aliases = "Greener Garden", []
    author.save()
    publish(author)
    install(export(author, out), away)
    kb = knowledge_base.get("garden", away)
    assert kb.title == "Greener Garden" and kb.aliases == [] and kb.installed


def test_versions_may_be_skipped(author, away, out):
    install(export(author, out), away)
    for _ in range(3):
        publish(author)
    assert install(export(author, out), away).previous == 1 and live(away) == 4


def test_old_versions_are_removed(author, away, out):
    for _ in range(5):
        install(export(author, out), away)
        publish(author)
    assert knowledge_base.get("garden", away).versions.numbers() == [3, 4, 5]


def test_several_stay_apart(author, home, away, out):
    kitchen = make_kb(home, "kitchen", {"soup.pdf": ["Simmer the soup."]})
    install(export(author, out), away)
    install(export(kitchen, out), away)
    assert knowledge_base.ids(away) == ["garden", "kitchen"]
    assert texts(away, "soup", "kitchen") and not texts(away, "soup", "garden")


def test_exporting_twice_gives_the_same_file(author, out):
    a = export(author, out).read_bytes()
    assert a == export(author, out).read_bytes()


def test_package_says_nothing_about_this_computer(author, home, out):
    author.sources = [{"id": "docs", "type": "folder", "path": str(home / "secret place")}]
    author.save()
    with zipfile.ZipFile(export(author, out)) as z:
        everything = b"".join(z.read(n) for n in z.namelist())
        assert sorted(z.namelist()) == ["index.sqlite", "manifest.json"]
    assert b"secret place" not in everything and str(home).encode() not in everything


def test_install_while_in_use(author, away, out):
    """Also on Windows, where files in use cannot be replaced (PKG-1, PKG-5)."""
    install(export(author, out), away)
    library = Library(EMBEDDER, away)
    find = lambda: library.search(library.choose("tulips"), "tulips", mode="keyword")[0].found  # noqa: E731
    assert not find().passages
    for _ in range(4):
        publish(author, MORE)
        install(export(author, out), away)
        assert find().version == live(away) and find().passages
    library.close()


# ------------------------------------------------------------------ who may update what
def test_one_that_is_maintained_here_is_not_overwritten(author, home, out):
    package = export(author, out)
    publish(author, MORE)
    with pytest.raises(KnowledgeError, match="maintained on this computer"):
        install(package, home)
    assert live(home) == 2 and not KnowledgeBase.load(author.folder).installed


def test_restoring_the_index_of_one_that_is_maintained_here(author, away, out):
    """As in a fresh copy of the project from Git: kb.json is there, the index is not."""
    package = export(author, out)
    (away / "garden").mkdir(parents=True)
    (away / "garden" / "kb.json").write_bytes((author.folder / "kb.json").read_bytes())
    install(package, away)
    kb = knowledge_base.get("garden", away)
    assert live(away) == 1 and not kb.installed and kb.sources == author.sources


def test_a_copy_of_the_project_is_updated_from_packages_until_it_syncs_itself(author, away, out, tmp_path):
    (away / "garden").mkdir(parents=True)
    config = (author.folder / "kb.json").read_bytes() + b"\n"  # as written by hand
    (away / "garden" / "kb.json").write_bytes(config)
    install(export(author, out), away)
    publish(author, MORE)
    install(export(author, out), away)
    assert live(away) == 2 and (away / "garden" / "kb.json").read_bytes() == config  # no change for Git

    (away / "garden" / "documents").mkdir()
    (away / "garden" / "documents" / "ferns.md").write_text("# Ferns\n\nFerns grow in damp and dark corners of it.\n")
    sync(knowledge_base.get("garden", away), EMBEDDER, accept_removals=True)
    publish(author, MORE)
    publish(author, MORE)
    with pytest.raises(KnowledgeError, match="maintained on this computer"):
        install(export(author, out), away)


def test_an_installed_one_is_not_synced(author, away, out, tmp_path):
    install(export(author, out), away)
    kb = knowledge_base.get("garden", away)
    with pytest.raises(KnowledgeError, match="came in a package"):
        sync(kb, EMBEDDER)
    with pytest.raises(KnowledgeError, match="came in a package"):
        source_list.add_folder(kb, tmp_path)


def test_same_name_but_another_product(author, tmp_path, away, out):
    install(export(author, out), away)
    other = make_kb(tmp_path / "elsewhere", "garden", {"x.pdf": ["Other product."]})
    with pytest.raises(KnowledgeError, match="another knowledge base that is also called 'garden'"):
        install(export(other, tmp_path / "x"), away)
    assert texts(away, "roses")


def test_same_version_with_other_content(author, away, out, tmp_path):
    package = export(author, out)
    install(package, away)
    with pytest.raises(KnowledgeError, match="already here, with other content"):
        install(rewrite(package, index=edit_index(tmp_path, "UPDATE documents SET title = 'x'")), away)


# ------------------------------------------------------------------ refused, and nothing changed
def _set(*path, value):
    def change(m):
        for key in path[:-1]:
            m = m[key]
        m[path[-1]] = value
    return change


@pytest.mark.parametrize("change, message", [
    (_set("format", value="knowledge-package/2"), "update the engine|reads 'knowledge-package/1'"),
    (_set("format", value="something"), "not a knowledge package"),
    (_set("requires", "index_schema", value="3"), "index format 3"),
    (_set("requires", "model_fingerprint", value="other"), "another embedding model"),
    (_set("knowledge_base", "id", value="../evil"), "not valid"), (_set("knowledge_base", "id", value="shed"), "another knowledge base"),
    (_set("knowledge_base", "uid", value="x"), "another knowledge base"), (_set("knowledge_base", "title", value=""), "not valid"),
    (_set("knowledge_base", "aliases", value="GG"), "not valid"), (_set("knowledge_base", "relevance_cutoff", value=9), "not valid"),
    (_set("version", "number", value=7), "describes another index"), (_set("version", "number", value=True), "not valid"),
    (_set("version", "number", value=-1), "not valid"), (_set("version", value=None), "not valid"),
    (_set("files", "index.sqlite", "sha256", value="0"), "does not match its checksum"),
    (_set("files", "index.sqlite", "bytes", value=10), "does not match its checksum"),
    (_set("files", "index.sqlite", "bytes", value=10**18), "disk space")])
def test_wrong_manifest(author, away, out, change, message):
    with pytest.raises(KnowledgeError, match=message):
        install(rewrite(export(author, out), change), away)
    assert knowledge_base.ids(away) == [] and not (away / "garden").exists() and not (away / ".installing").exists()


@pytest.mark.parametrize("sql, message", [
    ("DELETE FROM vectors WHERE passage_id = 1", "without a vector"), ("DROP TABLE documents", "damaged"),
    ("DROP TABLE meta", "not a readable index"), ("UPDATE meta SET value = 'x' WHERE key = 'kb_uid'", "another knowledge base"),
    ("UPDATE meta SET value = 'x' WHERE key = 'model_fingerprint'", "another index"),
    ("DELETE FROM meta WHERE key = 'vector_dimension'", "incomplete")])
def test_wrong_index(author, away, out, tmp_path, sql, message):
    with pytest.raises(KnowledgeError, match=message):
        install(rewrite(export(author, out), index=edit_index(tmp_path, sql)), away)
    assert not (away / "garden").exists()


@pytest.mark.parametrize("options", [{"extra": {"run.py": "print()"}}, {"extra": {"../../evil.txt": "x"}}, {"omit": ["index.sqlite"]},
                                     {"omit": ["manifest.json"]}, {"index": lambda d: b"not a database" * 100}])
def test_wrong_contents(author, away, out, options):
    with pytest.raises(KnowledgeError):
        install(rewrite(export(author, out), **options), away)
    assert not (away / "garden").exists() and not list(away.parent.rglob("evil.txt"))


def test_damaged_file(author, away, out):
    package = export(author, out)
    install(package, away)
    good = package.read_bytes()
    publish(author, MORE)
    newer = export(author, out).read_bytes()
    broken = package.with_name("broken.kb.zip")
    for data in (b"", b"text", newer[:len(newer) // 2], newer[:-10], newer[:3000] + bytes(200) + newer[3200:], good[:40]):
        broken.write_bytes(data)
        with pytest.raises(KnowledgeError):
            install(broken, away)
        assert live(away) == 1 and texts(away, "roses")
    with pytest.raises(KnowledgeError, match="no package"):
        install(package.with_name("missing.kb.zip"), away)


# ------------------------------------------------------------------ failures (PKG-1, PKG-3, PKG-4)
@pytest.mark.parametrize("step", ["publish", "switch", "save"])
def test_failed_install_leaves_the_old_version_working(author, away, out, monkeypatch, step):
    install(export(author, out), away)
    publish(author, MORE)
    package = export(author, out)

    def blocked(*_, **__):
        raise PermissionError("file in use")

    if step == "publish":
        monkeypatch.setattr(versions, "replace", blocked)
    elif step == "switch":
        monkeypatch.setattr(versions, "write_json", blocked)
    else:
        monkeypatch.setattr(KnowledgeBase, "save", blocked)
    with pytest.raises(KnowledgeError) as e:
        install(package, away)
    now = live(away)
    assert f"at version {now}" in str(e.value) and "Claude Code" in e.value.hint and "file in use" in str(e.value)
    assert now == (2 if step == "save" else 1) and texts(away, "roses")
    monkeypatch.undo()
    assert install(package, away).version == 2 and live(away) == 2 and texts(away, "tulips")
    assert not (away / ".installing").exists()


def test_failed_first_install_is_not_visible_and_can_be_repeated(author, away, out, monkeypatch):
    package = export(author, out)
    monkeypatch.setattr(KnowledgeBase, "save", lambda self: (_ for _ in ()).throw(PermissionError("in use")))
    with pytest.raises(KnowledgeError):
        install(package, away)
    assert knowledge_base.ids(away) == []
    monkeypatch.undo()
    install(package, away)
    assert texts(away, "roses")


def test_leftovers_of_a_crash_are_removed(author, away, out):
    (away / ".installing").mkdir(parents=True)
    (away / ".installing" / "index.sqlite").write_bytes(b"half")
    install(export(author, out), away)
    assert not (away / ".installing").exists()


def test_damaged_one_is_not_exported(author, out):
    with open(author.versions.current().index, "ab") as f:
        f.write(b"x")
    with pytest.raises(KnowledgeError, match="cannot be exported"):
        export(author, out)
    assert not out.exists() or not list(out.iterdir())


# ------------------------------------------------------------------ commands
def test_commands(author, home, away, out, monkeypatch, capsys):
    monkeypatch.setattr(cli, "Embedder", FakeEmbedder)

    def kb(at, *args):
        monkeypatch.setenv("KB_HOME", str(at))
        code = cli.main(list(args))
        o, e = capsys.readouterr()
        return code, o, e

    code, text, _ = kb(home, "export", "--to", str(out))
    package = str(out / "garden-v1.kb.zip")
    assert code == 0 and package in text and os.path.isfile(package)
    assert "valid: garden, version 1, 2 documents" in kb(away, "verify", package)[1] and knowledge_base.ids(away) == []
    assert json.loads(kb(away, "verify", package, "--json")[1])["valid"]
    assert "garden is now at version 1." in kb(away, "install", package)[1]
    assert "already at version 1" in kb(away, "install", package)[1]
    publish(author, MORE)
    text = kb(home, "export", "--to", str(out))[1]
    assert "may delete: garden-v1.kb.zip" in text
    r = json.loads(kb(away, "install", str(out / "garden-v2.kb.zip"), "--json")[1])
    assert r == {"id": "garden", "title": "Green Garden", "version": 2, "previous": 1, "changed": True}
    assert "Installed from a package" in kb(away, "status", "garden")[1]
    assert json.loads(kb(away, "status", "--json")[1])[0]["installed"] is True
    code, text, _ = kb(away, "rollback", "garden")
    assert code == 0 and "version 1" in text and "newer package" in text
    code, _, err = kb(away, "sync", "garden")
    assert code == 1 and "kb install" in err
    assert kb(away, "install", "nothing.kb.zip")[0] == 1
