"""Validate an exported runtime bundle in a scratch consumer project, without the original PDFs.

    uv run python scripts/test_bundle.py [dist/informatica-kb.tar.gz]

Step 1 (install, `uv sync`) may use the network / uv cache. Everything after it runs under the macOS
sandbox with networking denied, proving offline operation. Never touches the KB index or documents.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

KB = Path(__file__).resolve().parents[1]
UV = shutil.which("uv")
OFFLINE = ["sandbox-exec", "-p", "(version 1)(allow default)(deny network*)"] if shutil.which("sandbox-exec") else []
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("DOCRAG_", "VIRTUAL_ENV"))}
results: list[tuple[bool, str]] = []


def check(ok: bool, msg: str, detail: str = ""):
    results.append((ok, msg))
    print(f"{'PASS' if ok else 'FAIL'}  {msg}" + (f"\n      {detail}" if detail and not ok else ""))


def rag(bundle: Path, *args, offline=True) -> subprocess.CompletedProcess:
    cmd = [UV, "run", "--quiet", "--frozen", "--offline", "--directory", str(bundle), "rag", *args]
    return subprocess.run((OFFLINE if offline else []) + cmd, capture_output=True, encoding="utf-8", env=CLEAN_ENV)


def kb_export(index: Path, out: Path, *extra) -> Path:
    """Run `rag export --index-only` in the KB project against an alternative index file."""
    env = {**CLEAN_ENV, "DOCRAG_INDEX": str(index)}
    r = subprocess.run(OFFLINE + [UV, "run", "--quiet", "--frozen", "--directory", str(KB), "rag", "export",
                                  "--index-only", "--no-eval", "--out", str(out), *extra],
                       capture_output=True, encoding="utf-8", env=env)
    assert r.returncode == 0, r.stderr + r.stdout
    return out


def sha(p: Path) -> str:
    import hashlib
    return hashlib.sha256(p.read_bytes()).hexdigest()


class Mcp:
    """Minimal MCP stdio client around a long-running `rag-mcp` process."""

    def __init__(self, bundle: Path, log: Path):
        cmd = OFFLINE + [UV, "run", "--quiet", "--frozen", "--offline", "--directory", str(bundle), "rag-mcp"]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(log, "w", encoding="utf-8"),
                                  encoding="utf-8", env=CLEAN_ENV)
        self.n = 0
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}})
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def search(self, **args) -> tuple[bool, str]:
        r = self.rpc("tools/call", {"name": "search_docs", "arguments": args})["result"]
        return r["isError"], r["content"][0]["text"]

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=10)


def main():
    archive = Path(sys.argv[1]) if len(sys.argv) > 1 else KB / "dist" / "informatica-kb.tar.gz"
    tmp = Path(tempfile.mkdtemp(prefix="docrag-bundle-"))
    consumer = tmp / "demo-consumer"
    bundle = consumer / "tools" / "informatica-kb"
    print(f"scratch consumer project: {consumer}\n")

    # ---------------------------------------------------------------- 1. install (may use network/cache)
    (consumer / "tools").mkdir(parents=True)
    with tarfile.open(archive) as t:
        t.extractall(consumer / "tools", filter="data")
    pdfs = list(consumer.rglob("*.pdf")) + list(consumer.rglob("*.zip"))
    check(not pdfs and not (bundle / "documents").exists(), "bundle contains no PDFs / documents folder")
    t0 = time.perf_counter()
    r = subprocess.run([UV, "sync", "--frozen", "--quiet", "--directory", str(bundle)], capture_output=True,
                       encoding="utf-8", env=CLEAN_ENV)
    check(r.returncode == 0, f"uv sync --frozen ({time.perf_counter() - t0:.1f}s)", r.stderr)
    size = sum(p.stat().st_size for p in bundle.rglob("*") if p.is_file() and ".venv" not in p.parts)
    print(f"      bundle size without .venv: {size / 1e6:.1f} MB; archive {archive.stat().st_size / 1e6:.1f} MB")

    # ---------------------------------------------------------------- 2. offline verify + search
    print(f"\n-- offline from here on ({'sandbox-exec, network denied' if OFFLINE else 'NO SANDBOX AVAILABLE'})")
    r = rag(bundle, "verify")
    check(r.returncode == 0 and "VERIFIED" in r.stdout, "rag verify on fresh install", r.stdout + r.stderr)
    r = rag(bundle, "search", "run a taskflow from a specific step", "-k", "3")
    check(r.returncode == 0 and "MonitoringDataIntegrationJobs" in r.stdout, "CLI search returns cited passages",
          r.stderr)

    # ---------------------------------------------------------------- 3. long-running MCP server
    log = tmp / "mcp-stderr.log"
    mcp = Mcp(bundle, log)
    tools = [t["name"] for t in mcp.rpc("tools/list")["result"]["tools"]]
    check(tools == ["search_docs", "read_chunk", "list_documents"], f"MCP tools/list: {tools}")
    err, txt = mcp.search(query="secure agent proxy settings", k=2)
    check(not err and "p." in txt, "MCP search_docs works offline")
    err, txt = mcp.search(query="mapping templates", document="NEW_MappingsExcerpt", k=3)
    check(txt.startswith("No matching"), "new test document is not in the initial index")

    # ---------------------------------------------------------------- 4. build an index update in a KB scratch copy
    from docrag.index import sync  # KB-side code
    kb_scratch = tmp / "kb-scratch"
    shutil.copytree(KB / "documents", kb_scratch / "documents")
    shutil.copy2(KB / "index" / "docrag.sqlite", kb_scratch / "docrag.sqlite")
    import pypdfium2 as pdfium
    src = pdfium.PdfDocument(next((kb_scratch / "documents").rglob("CDI_October2026_Mappings_en.pdf")))
    new = pdfium.PdfDocument.new()
    new.import_pages(src, list(range(8, 20)))
    new.save(kb_scratch / "documents" / "Integration Cloud" / "NEW_MappingsExcerpt_en.pdf")
    sync(kb_scratch / "documents", kb_scratch / "docrag.sqlite", log=lambda m: None)
    upd = kb_export(kb_scratch / "docrag.sqlite", tmp / "update-g3")
    um = json.loads((upd / "manifest.json").read_text(encoding="utf-8"))
    check(um["kind"] == "index-update" and sorted(p.name for p in upd.iterdir()) == ["docrag.sqlite", "manifest.json"],
          f"index-only export: {um['index']['size'] / 1e6:.1f} MB, generation {um['index']['generation']}")

    # ---------------------------------------------------------------- 5. apply while the MCP server is running
    before = sha(bundle / "index" / "docrag.sqlite")
    t0 = time.perf_counter()
    r = rag(bundle, "apply-update", str(upd))
    check(r.returncode == 0 and "index updated" in r.stdout, f"apply-update ({time.perf_counter() - t0:.1f}s)",
          r.stdout + r.stderr)
    err, txt = mcp.search(query="mapping templates", document="NEW_MappingsExcerpt", k=3)
    check(not err and "NEW_MappingsExcerpt_en.pdf" in txt, "running MCP server serves the update without restart (L2)",
          txt[:200])
    r = rag(bundle, "verify")
    check(r.returncode == 0, "rag verify after update (manifest updated)", r.stdout)
    r = rag(bundle, "apply-update", str(upd))
    check(r.returncode == 0 and "already installed" in r.stdout, "re-applying the same update is a no-op")

    # ---------------------------------------------------------------- 6. rejected packages leave the index untouched
    cur = sha(bundle / "index" / "docrag.sqlite")

    def bad_pkg(name, mutate):
        d = tmp / name
        shutil.copytree(upd, d)
        mutate(d)
        r = rag(bundle, "apply-update", str(d))
        untouched = sha(bundle / "index" / "docrag.sqlite") == cur
        check(r.returncode != 0 and untouched, f"rejected: {name} -> {r.stderr.strip().removeprefix('error: ')[:110]}",
              r.stdout + r.stderr)

    def corrupt(d):
        b = bytearray((d / "docrag.sqlite").read_bytes())
        b[len(b) // 2] ^= 0xFF
        (d / "docrag.sqlite").write_bytes(bytes(b))

    def manifest_edit(d, fn):
        m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        fn(m)
        (d / "manifest.json").write_text(json.dumps(m), encoding="utf-8")

    def wrong_model_in_file(d):  # manifest claims the right model, the database itself says otherwise
        con = sqlite3.connect(d / "docrag.sqlite")
        con.execute("UPDATE meta SET value='deadbeefdeadbeef' WHERE key='model_fingerprint'")
        con.execute("UPDATE meta SET value='99' WHERE key='generation'")
        con.commit()
        con.close()
        manifest_edit(d, lambda m: m["index"].update(sha256=sha(d / "docrag.sqlite"),
                                                      size=(d / "docrag.sqlite").stat().st_size))

    bad_pkg("corrupted-bytes", corrupt)
    bad_pkg("manifest-wrong-model", lambda d: manifest_edit(d, lambda m: m["model"].update(fingerprint="0" * 16)))
    bad_pkg("manifest-newer-schema", lambda d: manifest_edit(d, lambda m: m["engine"].update(index_schema="2")))
    bad_pkg("db-built-with-other-model", wrong_model_in_file)
    old = kb_export(KB / "index" / "docrag.sqlite", tmp / "update-g2-old")
    r = rag(bundle, "apply-update", str(old))
    check(r.returncode != 0 and "older" in r.stderr, "rejected: downgrade to an older generation without --force")

    # ---------------------------------------------------------------- 7. L1 at the engine + L2 safe fallback
    # Bypass apply-update and swap an incompatible index in directly: server must keep serving the old one.
    evil = bundle / "index" / "evil.sqlite"
    shutil.copy2(bundle / "index" / "docrag.sqlite", evil)
    con = sqlite3.connect(evil)
    con.execute("UPDATE meta SET value='deadbeefdeadbeef' WHERE key='model_fingerprint'")
    con.commit()
    con.close()
    keep = bundle / "index" / "good.sqlite"
    os.link(bundle / "index" / "docrag.sqlite", keep)
    os.replace(evil, bundle / "index" / "docrag.sqlite")
    err, txt = mcp.search(query="mapping templates", document="NEW_MappingsExcerpt", k=1)
    check(not err and "NEW_MappingsExcerpt" in txt, "running server rejects incompatible swapped index, keeps serving")
    r = rag(bundle, "search", "taskflow")
    check(r.returncode != 0 and "embedding model" in r.stderr, "fresh engine refuses incompatible index (L1): "
          + r.stderr.strip().removeprefix("error: ")[:90])
    r = rag(bundle, "verify")
    check(r.returncode != 0, "rag verify flags the incompatible index")
    os.replace(keep, bundle / "index" / "docrag.sqlite")
    err, txt = mcp.search(query="mapping templates", document="NEW_MappingsExcerpt", k=1)
    check(not err and "NEW_MappingsExcerpt" in txt, "server recovers when a good index is restored")

    # ---------------------------------------------------------------- 8. rollback + tamper detection
    r = rag(bundle, "rollback")
    check(r.returncode == 0 and "generation 2" in r.stdout, "rollback to previous index", r.stdout + r.stderr)
    err, txt = mcp.search(query="mapping templates", document="NEW_MappingsExcerpt", k=1)
    check(txt.startswith("No matching"), "running server follows the rollback")
    r = rag(bundle, "verify")
    check(r.returncode == 0, "rag verify after rollback (manifest restored)", r.stdout)
    readme = bundle / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8") + "x", encoding="utf-8")
    r = rag(bundle, "verify")
    check(r.returncode != 0 and "README.md" in r.stdout, "rag verify detects a modified bundle file")

    mcp.close()
    reloads = [l.strip() for l in log.read_text(encoding="utf-8").splitlines() if l.startswith("docrag:")]
    print("\nMCP server log:\n  " + "\n  ".join(reloads))
    shutil.rmtree(tmp)
    failed = [m for ok, m in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed" + ("" if not failed else f"; FAILED: {failed}"))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
