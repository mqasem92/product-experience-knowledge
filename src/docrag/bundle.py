"""Portable runtime bundle: export (KB project) and verify / apply-update / rollback (consumer side).

Two artifact kinds, both described by a manifest.json:
  runtime-bundle  engine code + uv.lock + model + index      -> first install in a consumer project
  index-update    docrag.sqlite only                          -> every later knowledge refresh
See docs/INTEGRATION.md.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tarfile
import time
from pathlib import Path

from . import __version__, compat, config

FORMAT = "docrag-bundle/1"
RUNTIME_FILES = ["pyproject.toml", "uv.lock", ".python-version"]
BUNDLE_MCP = {"mcpServers": {"informatica-docs": {
    "command": "uv", "args": ["run", "--quiet", "--frozen", "--directory", "${CLAUDE_PROJECT_DIR:-.}", "rag-mcp"]}}}
BUNDLE_GITIGNORE = ".venv/\n__pycache__/\nindex/*.new\nindex/*.bak\nindex/.check-*\nmanifest.json.bak\n"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _write(path: Path, text: str):
    path.write_text(text, encoding="utf-8", newline="\n")  # same bytes on every platform


def _snapshot(src: Path, dst: Path):
    """Consistent copy of a (possibly live) SQLite database via the online backup API."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def _deep_check(db: Path) -> list[str]:
    """Full integrity check (incl. FTS) on a throwaway copy, so the checked file itself is never written."""
    tmp = db.with_name(f".check-{db.name}")
    shutil.copy2(db, tmp)
    try:
        return compat.db_problems(tmp, deep=True)
    finally:
        tmp.unlink(missing_ok=True)


def _model_section() -> dict:
    return {"name": config.MODEL_NAME, "fingerprint": compat.model_fingerprint(),
            "files": {p.name: compat.sha256_file(p) for p in sorted(config.MODEL_DIR.iterdir()) if p.is_file()
                      and not p.name.startswith(".") and p.suffix in (".onnx", ".json")}}


def _index_section(db: Path, rel: str) -> dict:
    return {"file": rel, "sha256": compat.sha256_file(db), "size": db.stat().st_size, **compat.index_summary(db)}


def _evaluation(db: Path) -> dict | None:
    qfile = config.ROOT / "eval" / "questions.jsonl"
    if not qfile.exists():
        return None
    from . import evaluate
    n = sum(1 for line in qfile.read_text(encoding="utf-8").splitlines() if line.strip())
    return {"measured_at": _now(), **evaluate.summary(evaluate.run(qfile, index_path=db, quiet=True), n)}


# --------------------------------------------------------------------------- export (KB project)
def export(out: Path | None = None, index_only: bool = False, run_eval: bool = True, archive: bool = False,
           log=print) -> Path:
    src = config.INDEX_PATH
    meta = compat.read_meta_file(src)
    compat.check_compatible(meta)  # never export an index that does not match the bundled model
    gen = int(meta.get("generation", 0))
    if out is None:
        name = f"index-update-g{gen}-{time.strftime('%Y%m%d-%H%M')}" if index_only else "informatica-kb"
        out = config.ROOT / "dist" / name
    if out.exists() and any(out.iterdir()):
        raise RuntimeError(f"{out} already exists and is not empty; choose another --out or remove it")

    tmp = out.with_name(out.name + ".partial")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        if index_only:
            rel = "docrag.sqlite"
        else:
            for f in RUNTIME_FILES:  # the bundle has its own project files: this project is no longer only docrag
                own = config.ROOT / "legacy-bundle" / f
                shutil.copy2(own if own.exists() else config.ROOT / f, tmp / f)
            (tmp / "src" / "docrag").mkdir(parents=True)
            for f in sorted((config.ROOT / "src" / "docrag").glob("*.py")):
                shutil.copy2(f, tmp / "src" / "docrag" / f.name)
            (tmp / "models" / config.MODEL_DIR.name).mkdir(parents=True)
            for name in _model_section()["files"]:
                shutil.copy2(config.MODEL_DIR / name, tmp / "models" / config.MODEL_DIR.name / name)
            doc = config.ROOT / "docs" / "INTEGRATION.md"
            if doc.exists():
                shutil.copy2(doc, tmp / "README.md")
            _write(tmp / ".mcp.json", json.dumps(BUNDLE_MCP, indent=2) + "\n")
            _write(tmp / ".gitignore", BUNDLE_GITIGNORE)
            rel = "index/docrag.sqlite"

        db = tmp / rel
        log(f"snapshot {src.name} (generation {gen}) ...")
        _snapshot(src, db)
        problems = _deep_check(db)
        if problems:
            raise RuntimeError("exported index failed integrity checks: " + "; ".join(problems))

        manifest = {"format": FORMAT, "kind": "index-update" if index_only else "runtime-bundle",
                    "created_at": _now(),
                    "engine": {"version": __version__, "index_schema": config.INDEX_SCHEMA_VERSION},
                    "model": _model_section()}
        if run_eval:
            log("running retrieval evaluation (informational) ...")
            manifest["evaluation"] = _evaluation(db)
        manifest["index"] = _index_section(db, rel)  # hash last: nothing touches the file afterwards
        if not index_only:
            manifest["files"] = {p.relative_to(tmp).as_posix(): compat.sha256_file(p)
                                 for p in sorted(tmp.rglob("*")) if p.is_file() and p != db}
        _write(tmp / "manifest.json", json.dumps(manifest, indent=1) + "\n")

        if out.exists():
            out.rmdir()
        os.replace(tmp, out)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise

    if archive:
        tgz = out.with_name(out.name + ".tar.gz")
        with tarfile.open(tgz, "w:gz") as t:
            t.add(out, arcname=out.name)
        log(f"archive: {tgz} ({tgz.stat().st_size / 1e6:.1f} MB)")
    return out


# --------------------------------------------------------------------------- consumer side
def load_manifest(path: Path = config.MANIFEST_PATH) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def verify(root: Path = config.ROOT) -> tuple[bool, list[str]]:
    """Check file checksums (bundle), index/model compatibility and database integrity. Read-only."""
    lines, ok = [], True

    def bad(msg):
        nonlocal ok
        ok = False
        lines.append(f"FAIL  {msg}")

    man = load_manifest(root / "manifest.json")
    if man is None:
        lines.append("info  no manifest.json: development project (file checksums skipped)")
    else:
        lines.append(f"info  {man['kind']} exported {man['created_at']}, engine {man['engine']['version']}")
        changed = [rel for rel, sha in man.get("files", {}).items()
                   if not (root / rel).is_file() or compat.sha256_file(root / rel) != sha]
        if changed:
            bad(f"{len(changed)} file(s) missing or modified: {', '.join(changed[:5])}")
        else:
            lines.append(f"ok    {len(man.get('files', {}))} runtime files match their checksums")
        idx = man["index"]
        if compat.sha256_file(config.INDEX_PATH) != idx["sha256"]:
            bad("index checksum differs from manifest (modified or not installed via apply-update)")
        else:
            lines.append(f"ok    index checksum matches manifest (generation {idx['generation']})")

    if not config.INDEX_PATH.exists():
        bad(f"index not found: {config.INDEX_PATH}")
        return ok, lines
    s = compat.index_summary(config.INDEX_PATH)
    try:
        compat.check_compatible(compat.read_meta_file(config.INDEX_PATH))
        lines.append(f"ok    compatible: schema {s['schema_version']}, model {s['model_fingerprint']}")
    except compat.IncompatibleIndexError as e:
        bad(str(e))
    problems = compat.db_problems(config.INDEX_PATH)
    if problems:
        bad("database: " + "; ".join(problems))
    else:
        lines.append(f"ok    database integrity ({s['documents']} documents, {s['chunks']} chunks, "
                     f"updated {s['updated_at']})")
    return ok, lines


def apply_update(pkg: Path, force: bool = False, log=print) -> dict:
    """Validate an index-update package and atomically swap it in. Running engines reload by themselves."""
    man = load_manifest(pkg / "manifest.json")
    if man is None or man.get("format") != FORMAT or man.get("kind") != "index-update":
        raise RuntimeError(f"{pkg} is not an index-update package (manifest.json missing or wrong kind)")
    src = pkg / man["index"]["file"]
    if not src.is_file() or src.stat().st_size != man["index"]["size"] or \
            compat.sha256_file(src) != man["index"]["sha256"]:
        raise RuntimeError("package index is missing or corrupt (size/SHA-256 mismatch with its manifest)")
    if man["engine"]["index_schema"] != config.INDEX_SCHEMA_VERSION:
        raise RuntimeError(f"update needs index schema {man['engine']['index_schema']}, this runtime supports "
                           f"{config.INDEX_SCHEMA_VERSION}: install a new runtime bundle instead")
    local_fp = compat.model_fingerprint()
    if man["model"]["fingerprint"] != local_fp:
        raise RuntimeError(f"update was built with model {man['model']['fingerprint']}, local model is "
                           f"{local_fp}: install a new runtime bundle (model + index) instead")

    dst = config.INDEX_PATH
    cur = compat.index_summary(dst) if dst.exists() else None
    if cur is not None:
        if compat.sha256_file(dst) == man["index"]["sha256"]:
            log("already installed (identical index); nothing to do")
            return {"changed": False, "generation": cur["generation"]}
        if man["index"]["generation"] < cur["generation"] and not force:
            raise RuntimeError(f"update is older (generation {man['index']['generation']}) than the installed "
                               f"index ({cur['generation']}); use --force to downgrade")

    staged = dst.with_name(dst.name + ".new")
    shutil.copy2(src, staged)
    try:
        if compat.sha256_file(staged) != man["index"]["sha256"]:
            raise RuntimeError("copy verification failed")
        compat.check_compatible(compat.read_meta_file(staged))  # what the file says, not just its manifest
        problems = compat.db_problems(staged) + _deep_check(staged)
        if problems:
            raise RuntimeError("update failed integrity checks: " + "; ".join(problems))
        bak = dst.with_name(dst.name + ".bak")
        if dst.exists():
            bak.unlink(missing_ok=True)
            try:
                os.link(dst, bak)  # instant backup (same inode) ...
            except OSError:
                shutil.copy2(dst, bak)  # ... or a copy where hard links are unsupported
        try:
            os.replace(staged, dst)  # atomic: readers see either the old or the new file, never a partial one
        except PermissionError as e:
            raise RuntimeError("index file is locked (Windows): close Claude Code sessions using it and retry") from e
    finally:
        staged.unlink(missing_ok=True)

    local = load_manifest()
    if local is not None:
        shutil.copy2(config.MANIFEST_PATH, config.MANIFEST_PATH.with_name("manifest.json.bak"))
        local["index"] = {**man["index"], "file": "index/docrag.sqlite"}
        local["evaluation"] = man.get("evaluation")
        local["index_applied_at"] = _now()
        _write(config.MANIFEST_PATH, json.dumps(local, indent=1) + "\n")
    new = compat.index_summary(dst)
    log(f"index updated: generation {cur['generation'] if cur else '-'} -> {new['generation']}, "
        f"{cur['documents'] if cur else 0} -> {new['documents']} documents, {new['chunks']} chunks. "
        "Running MCP servers reload automatically on their next query.")
    return {"changed": True, "old": cur, "new": new}


def rollback(log=print) -> None:
    dst = config.INDEX_PATH
    bak = dst.with_name(dst.name + ".bak")
    if not bak.exists():
        raise RuntimeError("no previous index (index/docrag.sqlite.bak) to roll back to")
    os.replace(bak, dst)
    mbak = config.MANIFEST_PATH.with_name("manifest.json.bak")
    if mbak.exists():
        os.replace(mbak, config.MANIFEST_PATH)
    log(f"rolled back to generation {compat.index_summary(dst)['generation']}")
