"""End-to-end test of incremental indexing on a scratch copy of the docs folder + index.

    uv run python scripts/test_incremental.py

Scenarios: no-op, touch (mtime only), add, duplicate, update, delete duplicate copy, delete document,
plus FTS/vector consistency and live reload of a running Engine.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import pypdfium2 as pdfium

from docrag import config
from docrag.index import sync
from docrag.search import Engine

ROOT = config.ROOT
quiet = lambda m: None  # noqa: E731


def excerpt(src: Path, dst: Path, pages: range):
    """Write a new PDF made of a page range of src (=> new, distinct content)."""
    s = pdfium.PdfDocument(src)
    d = pdfium.PdfDocument.new()
    d.import_pages(s, list(pages))
    dst.parent.mkdir(parents=True, exist_ok=True)
    d.save(dst)


def check_consistency(idx: Path) -> dict:
    con = sqlite3.connect(idx)
    q = lambda s: con.execute(s).fetchone()[0]  # noqa: E731
    con.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('integrity-check')")  # raises if FTS is corrupt
    r = {
        "documents": q("SELECT count(*) FROM documents"),
        "files": q("SELECT count(*) FROM files"),
        "chunks": q("SELECT count(*) FROM chunks"),
        "vectors": q("SELECT count(*) FROM vectors"),
        "orphan_chunks": q("SELECT count(*) FROM chunks WHERE doc_id NOT IN (SELECT id FROM documents)"),
        "orphan_vectors": q("SELECT count(*) FROM vectors WHERE chunk_id NOT IN (SELECT id FROM chunks)"),
        "docs_without_file": q("SELECT count(*) FROM documents WHERE id NOT IN (SELECT doc_id FROM files)"),
    }
    con.close()
    assert r["chunks"] == r["vectors"] and not r["orphan_chunks"] and not r["orphan_vectors"] \
        and not r["docs_without_file"], r
    return r


def step(name, docs, idx, expect: dict):
    t = time.perf_counter()
    rep = sync(docs, idx, log=quiet)
    dt = time.perf_counter() - t
    got = {"added": len(rep.added_files), "updated": len(rep.updated_files), "deleted": len(rep.deleted_files),
           "indexed": rep.docs_indexed, "removed": rep.docs_removed}
    ok = all(got[k] == v for k, v in expect.items())
    cons = check_consistency(idx)
    print(f"{'PASS' if ok else 'FAIL'}  {name:<48} {dt:6.2f}s  {got}  -> docs={cons['documents']} "
          f"files={cons['files']} chunks={cons['chunks']}")
    if not ok:
        print("      expected", expect)
    return ok, rep


def main():
    tmp = Path(tempfile.mkdtemp(prefix="docrag-incr-"))
    docs, idx = tmp / "documents", tmp / "index.sqlite"
    shutil.copytree(config.DOCS_DIR, docs)        # APFS clones -> cheap
    shutil.copy2(config.INDEX_PATH, idx)          # start from the prebuilt index
    print(f"scratch: {tmp}\n")
    eng = Engine(idx)
    gen0 = eng._gen
    results = []

    tasks = next(docs.rglob("CDI_October2026_Tasks_en.pdf"))
    mappings = next(docs.rglob("CDI_October2026_Mappings_en.pdf"))

    # 1. fresh clone of the repo: identical content but different mtimes -> rehash only, no re-index
    results.append(step("no-op (nothing changed)", docs, idx, dict(added=0, updated=0, deleted=0, indexed=0, removed=0)))
    for p in docs.rglob("*.pdf"):
        os.utime(p, None)
    results.append(step("touch all files (mtime only, e.g. git clone)", docs, idx,
                        dict(added=0, updated=0, deleted=0, indexed=0, removed=0)))

    # 2. add a genuinely new document
    new_doc = docs / "Integration Cloud" / "NEW_MappingsExcerpt_en.pdf"
    excerpt(mappings, new_doc, range(8, 20))
    ok, _ = step("add new document", docs, idx, dict(added=1, indexed=1, removed=0))
    results.append(ok)
    hits = Engine(idx).search("mapping templates", k=10, document="NEW_MappingsExcerpt")
    print(f"      new doc searchable: {bool(hits)} ({len(hits)} hits)")
    results.append((bool(hits), None))

    # 3. duplicate of an existing doc in another folder -> mapped, not re-indexed
    dup = docs / "Data Governance and Catalog" / "copy_of_Tasks.pdf"
    shutil.copy2(tasks, dup)
    results.append(step("add duplicate (same bytes, new path)", docs, idx, dict(added=1, indexed=0, removed=0)))

    # 4. update: replace a document with different content (first 60 pages only)
    tmp_pdf = tmp / "tasks_v2.pdf"
    excerpt(tasks, tmp_pdf, range(0, 60))
    shutil.copy2(tmp_pdf, tasks)
    # the duplicate copy still has the old bytes -> old doc survives under the copy's path
    results.append(step("update document (dup copy keeps old version)", docs, idx,
                        dict(updated=1, indexed=1, removed=0)))

    # 5. delete the duplicate copy -> old version now has no file -> removed
    dup.unlink()
    results.append(step("delete last copy of old version", docs, idx, dict(deleted=1, indexed=0, removed=1)))

    # 6. delete a document entirely
    new_doc.unlink()
    results.append(step("delete document", docs, idx, dict(deleted=1, removed=1)))
    hits = Engine(idx).search("mapping templates", k=10, document="NEW_MappingsExcerpt")
    print(f"      deleted doc gone from results: {not hits}")
    results.append((not hits, None))

    # 7. a long-running Engine (MCP server) picks up the changes automatically
    eng.search("test")
    print(f"PASS  running engine reloaded after re-index: generation {gen0} -> {eng._gen}"
          if eng._gen != gen0 else "FAIL  running engine did not reload")
    results.append((eng._gen != gen0, None))

    # 8. safety: empty / missing docs folder must not wipe the index
    try:
        sync(tmp / "missing", idx, log=quiet)
        print("FAIL  missing docs folder accepted")
        results.append((False, None))
    except FileNotFoundError:
        print("PASS  missing documents folder refused (index untouched)")
        results.append((True, None))

    passed = all(r[0] if isinstance(r, tuple) else r for r in results)
    shutil.rmtree(tmp)
    print("\nALL PASSED" if passed else "\nSOME CHECKS FAILED")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
