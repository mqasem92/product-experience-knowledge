"""Packages: one version of one knowledge base in a file, to use on another computer or in another project.

    <name>-v<number>.kb.zip
        manifest.json   which knowledge base and version, what the engine needs, and the checksum of the index
        index.sqlite    the index, unchanged

Data only, no program code. docs/PACKAGE-FORMAT.md is the specification. Installing puts the version beside those
that are there and switches to it last, so a package that is refused, or an install that fails, changes nothing.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from filelock import FileLock, Timeout

from .. import __version__
from ..errors import KnowledgeError
from ..files import replace, sha256_file
from ..indexing import store
from ..indexing.embedder import Embedder
from . import health
from .knowledge_base import CONFIG, DEFAULT_RELEVANCE_CUTOFF, KnowledgeBase, valid_id

FORMAT = "knowledge-package/1"
ENDING = ".kb.zip"
_MANIFEST, _INDEX = "manifest.json", "index.sqlite"
_LARGEST_MANIFEST = 1 << 20
_DATE = (1980, 1, 1, 0, 0, 0)  # fixed, so that exporting a version twice gives the same file


@dataclass
class Installed:
    id: str
    title: str
    version: int
    previous: int | None  # live before
    changed: bool         # False: it was live already


# ------------------------------------------------------------------ export
def export(kb: KnowledgeBase, folder: Path, embedder: Embedder) -> Path:
    """Write the live version to `folder`."""
    if problems := health.check(kb.folder, embedder, thorough=True).problems:
        raise KnowledgeError(f"{kb.id!r} cannot be exported: {'; '.join(problems)}")
    version = kb.versions.current()
    if version is None:
        raise KnowledgeError(f"{kb.id!r} has no index yet", f"run: kb sync {kb.id}")
    folder.mkdir(parents=True, exist_ok=True)
    package = folder / f"{kb.id}-v{version.number}{ENDING}"
    unfinished = folder / f".{package.name}.partial"
    try:
        with zipfile.ZipFile(unfinished, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(_entry(_MANIFEST), json.dumps(_describe(kb, version), indent=2, ensure_ascii=False) + "\n")
            entry = _entry(_INDEX)
            entry.file_size = version.index.stat().st_size
            with open(version.index, "rb") as source, z.open(entry, "w") as target:
                shutil.copyfileobj(source, target, 1 << 20)
        replace(unfinished, package)
    except OSError as e:
        raise KnowledgeError(f"the package could not be written: {e}") from e
    finally:
        unfinished.unlink(missing_ok=True)
    return package


def _entry(name: str) -> zipfile.ZipInfo:
    entry = zipfile.ZipInfo(name, _DATE)
    entry.compress_type = zipfile.ZIP_DEFLATED
    return entry


def _describe(kb: KnowledgeBase, version) -> dict:
    info = version.info()
    con = store.open_readonly(version.index)
    try:
        meta, counts = store.read_meta(con), store.counts(con)
        sources = [{"label": r["label"], "type": r["type"], "url": r["url"]} for r in con.execute("SELECT * FROM sources ORDER BY id")]
        stale = con.execute("SELECT count(*) FROM documents WHERE status = 'stale'").fetchone()[0]
    finally:
        con.close()
    return {
        "format": FORMAT,
        "knowledge_base": {"id": kb.id, "uid": kb.uid, "title": kb.title, "description": kb.description,
                           "aliases": kb.aliases, "relevance_cutoff": kb.relevance_cutoff},
        "version": {"number": version.number, "published_at": info.get("published_at"), "synced_at": meta.get("synced_at")},
        "requires": {"index_schema": meta["schema_version"], "model_fingerprint": meta["model_fingerprint"]},
        "content": {**counts, "stale_documents": stale, "sources": sources, "quality": info.get("quality")},
        "files": {_INDEX: {"sha256": info["index_sha256"], "bytes": version.index.stat().st_size}},
        "made_with": f"knowledge-engine {__version__}"}


# ------------------------------------------------------------------ verify
def verify(package: Path, embedder: Embedder, working_folder: Path) -> dict:
    """The manifest of a package that this engine can use. Raises KnowledgeError if it cannot.

    `working_folder` must exist. Afterwards it holds the index.
    """
    if not package.is_file():
        raise KnowledgeError(f"there is no package {package}")
    try:
        with zipfile.ZipFile(package) as z:
            manifest = _read_manifest(z)
            _check_requirements(manifest, embedder)
            _extract(z, manifest, working_folder / _INDEX)
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError) as e:
        raise KnowledgeError(f"the package is damaged: {e}", "copy or download it again") from e
    _check_index(working_folder / _INDEX, manifest)
    return manifest


def _read_manifest(z: zipfile.ZipFile) -> dict:
    entries = {e.filename: e for e in z.infolist()}
    if _MANIFEST not in entries or entries[_MANIFEST].file_size > _LARGEST_MANIFEST:
        raise KnowledgeError("this is not a knowledge package", "packages are made with: kb export")
    try:
        manifest = json.loads(z.read(_MANIFEST).decode("utf-8"))
    except ValueError as e:
        raise KnowledgeError(f"the package's manifest is damaged: {e}") from e

    def require(ok: bool, problem: str, hint: str = ""):
        if not ok:
            raise KnowledgeError(f"the package cannot be used: {problem}", hint)

    require(isinstance(manifest, dict) and str(manifest.get("format", "")).startswith("knowledge-package/"),
            "it is not a knowledge package")
    require(manifest["format"] == FORMAT, f"its format is {manifest['format']!r}; this engine reads {FORMAT!r}",
            "update the engine")
    require(sorted(e.filename for e in z.infolist()) == sorted((_MANIFEST, _INDEX)), "it holds unexpected files")
    try:
        kb, number = manifest["knowledge_base"], manifest["version"]["number"]
        requires, index = manifest["requires"], manifest["files"][_INDEX]
        cutoff = kb.get("relevance_cutoff", DEFAULT_RELEVANCE_CUTOFF)
        ok = (valid_id(kb["id"]) and all(isinstance(kb[k], str) and kb[k].strip() for k in ("uid", "title"))
              and isinstance(kb.get("description", ""), str)
              and isinstance(kb.get("aliases", []), list) and all(isinstance(a, str) for a in kb.get("aliases", []))
              and isinstance(cutoff, (int, float)) and 0 <= cutoff <= 1
              and type(number) is int and number >= 1
              and all(isinstance(requires[k], str) for k in ("index_schema", "model_fingerprint"))
              and isinstance(index["sha256"], str) and type(index["bytes"]) is int)
    except (KeyError, TypeError, AttributeError):
        ok = False
    require(ok, "its manifest is incomplete or not valid")
    return manifest


def _check_requirements(manifest: dict, embedder: Embedder) -> None:
    needs = manifest["requires"]
    if needs["index_schema"] != store.SCHEMA_VERSION:
        raise KnowledgeError(f"the package uses index format {needs['index_schema']}; this engine reads format "
                             f"{store.SCHEMA_VERSION}", "update the engine, or get a package made with the same engine version")
    if needs["model_fingerprint"] != embedder.fingerprint:
        raise KnowledgeError(f"the package was made with another embedding model ({needs['model_fingerprint']}, "
                             f"installed: {embedder.fingerprint})", "use the same engine version on both sides")


def _extract(z: zipfile.ZipFile, manifest: dict, target: Path) -> None:
    expected = manifest["files"][_INDEX]
    if shutil.disk_usage(target.parent).free < expected["bytes"]:
        raise KnowledgeError(f"not enough disk space: {expected['bytes'] / 1e6:.0f} MB are needed")
    digest, size = hashlib.sha256(), 0
    with z.open(_INDEX) as source, open(target, "wb") as f:
        while block := source.read(1 << 20):
            size += len(block)
            if size > expected["bytes"]:
                break
            digest.update(block)
            f.write(block)
    if size != expected["bytes"] or digest.hexdigest() != expected["sha256"]:
        raise KnowledgeError("the package is damaged: its index does not match its checksum", "copy or download it again")


def _check_index(index: Path, manifest: dict) -> None:
    """The index must be what the manifest says, and sound."""
    about, number = manifest["knowledge_base"], manifest["version"]["number"]
    con = store.open_readonly(index)
    try:
        meta = store.read_meta(con)
        store.check_identity(meta, about["id"], about["uid"])
        if meta["model_fingerprint"] != manifest["requires"]["model_fingerprint"] or meta.get("version") != str(number):
            raise KnowledgeError("the package is not valid: its manifest describes another index")
        if problems := store.problems(con):
            raise KnowledgeError(f"the package is damaged: {'; '.join(problems)}")
    except sqlite3.Error as e:
        raise KnowledgeError(f"the package is damaged: {e}") from e
    finally:
        con.close()


# ------------------------------------------------------------------ install
_REASON = "installed from a package"  # how a version says that it was not made on this computer


def install(package: Path, home: Path, embedder: Embedder) -> Installed:
    """Install a knowledge base, or update the one that is there."""
    home.mkdir(parents=True, exist_ok=True)
    with _working_folder(home) as folder:
        manifest = verify(package, embedder, folder)
        about, number = manifest["knowledge_base"], manifest["version"]["number"]
        target = home / about["id"]
        existing = KnowledgeBase.load(target) if (target / CONFIG).exists() else None
        if existing:
            _check_may_update(existing, about["uid"])
        kb = existing if existing and not existing.installed else KnowledgeBase(
            target, about["uid"], about["title"], about.get("description", ""), list(about.get("aliases", [])),
            installed=True, relevance_cutoff=about.get("relevance_cutoff", DEFAULT_RELEVANCE_CUTOFF),
            **({"keep_versions": existing.keep_versions} if existing else {}))
        target.mkdir(exist_ok=True)
        with kb.lock():
            before = kb.versions.current()
            result = Installed(kb.id, kb.title, number, before.number if before else None,
                               changed=before is None or before.number != number)
            try:
                _go_live(kb, folder / _INDEX, manifest)
                if kb.installed:  # otherwise kb.json is from Git, and stays as it is there
                    kb.save()  # last: until now a new one is not visible
            except OSError as e:
                raise _failed(kb, number, e) from e
            kb.versions.clean_up(kb.keep_versions)
    return result


@contextmanager
def _working_folder(home: Path) -> Iterator[Path]:
    """One install at a time. What a crashed one left behind is removed."""
    folder = home / ".installing"
    try:
        with FileLock(home / ".installing.lock", timeout=0):
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(exist_ok=True)
            try:
                yield folder
            finally:
                shutil.rmtree(folder, ignore_errors=True)
    except Timeout:
        raise KnowledgeError("another package is being installed", "wait for it to finish") from None


def _check_may_update(kb: KnowledgeBase, uid: str) -> None:
    if kb.uid != uid:
        raise KnowledgeError(f"the package is for another knowledge base that is also called {kb.id!r}; nothing was changed",
                             f"to use it instead, first move away the folder {kb.folder}")
    live = kb.versions.current()
    if not kb.installed and live is not None and live.info().get("reason") != _REASON:
        raise KnowledgeError(f"{kb.id!r} is maintained on this computer, so it is not updated from packages",
                             f"to update it: kb sync {kb.id}\nto try the package: set KB_HOME to another folder")


def _go_live(kb: KnowledgeBase, index: Path, manifest: dict) -> None:
    number, versions = manifest["version"]["number"], kb.versions
    live = versions.current()
    if number in versions.numbers():  # installed before
        here = versions.folder / str(number) / _INDEX
        if not here.is_file() or sha256_file(here) != manifest["files"][_INDEX]["sha256"]:
            raise KnowledgeError(f"version {number} of {kb.id!r} is already here, with other content; nothing was changed",
                                 f"if it is damaged: delete the folder {here.parent} and install again")
        if live is None or number >= live.number:
            versions.switch_to(number)
            return
    if number < versions.next_number():
        raise KnowledgeError(f"the package holds version {number} of {kb.id!r}, which is older than what you have"
                             + (f" (version {live.number})" if live else "") + "; nothing was changed",
                             f"to go back to an earlier version: kb rollback {kb.id}")
    with versions.candidate() as candidate:
        replace(index, candidate / _INDEX)
        content = manifest.get("content", {})
        versions.publish(candidate, {"reason": _REASON,
                                     **{k: content[k] for k in ("documents", "passages") if k in content}}, number)


def _failed(kb: KnowledgeBase, number: int, e: OSError) -> KnowledgeError:
    """Says what is really there now, not what should be."""
    try:
        live = kb.versions.current()
        state = f"{kb.id!r} is at version {live.number}" if live else f"{kb.id!r} is not installed"
    except KnowledgeError as problem:
        state = str(problem)
    return KnowledgeError(f"version {number} could not be installed completely: {e}\nNow {state}.",
                          "close programs that use these files, such as Claude Code, and install again")
