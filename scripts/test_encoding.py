"""Every passage must travel through the MCP server and the CLI intact, whatever the system's default encoding.

    python scripts/test_encoding.py                       this project
    python scripts/test_encoding.py <installed engine>    an installed bundle (uses its own .venv)

Reads all passages over MCP, once with the platform default encoding and once with a deliberately hostile one (ASCII),
because the defect appeared only where the default is not UTF-8 (Windows). Read-only.
"""
from __future__ import annotations

import json
import os
import queue
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PYTHON = str(VENV if VENV.exists() else sys.executable)
INDEX = ROOT / "index" / "docrag.sqlite"
QUERY = "résumé – “data” ─ 日本 \U0001f600"
failures: list[str] = []


def env(**extra) -> dict:
    base = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING") and not k.startswith("DOCRAG_")}
    return {**base, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "0", **extra}


def check(ok: bool, name: str, detail: str = ""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        failures.append(name)


class Mcp:
    def __init__(self, **extra):
        self.p = subprocess.Popen([PYTHON, "-m", "docrag.mcp_server"], cwd=ROOT, env=env(**extra),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        self.n, self.crlf = 0, False
        self.ask("initialize", {})

    def _pump(self):
        for line in self.p.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def ask(self, method: str, params: dict, ascii_request: bool = False) -> dict:
        self.n += 1
        msg = {"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}
        self.p.stdin.write(json.dumps(msg, ensure_ascii=ascii_request).encode("utf-8") + b"\n")
        self.p.stdin.flush()
        line = self.lines.get(timeout=90)
        if line is None:
            raise EOFError("server stopped")
        if line.endswith(b"\r\n"):
            self.crlf = True
        reply = json.loads(line.decode("utf-8"))  # strict: invalid UTF-8 raises
        assert reply["id"] == self.n
        return reply

    def tool(self, name: str, ascii_request: bool = False, **args) -> tuple[str, bool]:
        r = self.ask("tools/call", {"name": name, "arguments": args}, ascii_request)["result"]
        return r["content"][0]["text"], r["isError"]

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        self.p.wait(timeout=20)


def all_passages(label: str, rows: list, **extra):
    """Compare every passage with the database; restart the server after a crash so all failures are counted."""
    mcp, crashed, corrupt = Mcp(**extra), 0, 0
    for cid, text in rows:
        try:
            got, _ = mcp.tool("read_chunk", chunk_id=cid, neighbors=0)
            corrupt += not got.endswith(text)
        except (EOFError, OSError):
            crashed += 1
            mcp.close()
            mcp = Mcp(**extra)
        except ValueError:  # invalid UTF-8
            corrupt += 1
    mcp.close()
    check(not crashed and not corrupt, f"MCP, {label}: all {len(rows)} passages intact",
          f"{crashed} crashed the server, {corrupt} corrupted" if crashed or corrupt else "")


def main() -> int:
    con = sqlite3.connect(f"file:{INDEX.as_posix()}?mode=ro", uri=True)
    rows = [tuple(r) for r in con.execute("SELECT id, text FROM chunks ORDER BY id")]
    con.close()
    special = [r for r in rows if any(ord(c) > 255 for c in r[1])]
    print(f"engine: {ROOT}\npassages: {len(rows)}, with characters beyond Latin-1: {len(special)}\n")

    all_passages("platform default encoding", rows)
    all_passages("ASCII default encoding", special[:200], PYTHONIOENCODING="ascii")

    try:
        mcp = Mcp()
        mcp.tool("search_docs", query="data", k=1)
        direct = [mcp.tool("search_docs", ascii_request=a, query=QUERY, k=5) for a in (False, True)]
        hits = [t.rsplit("\n\n(", 1)[0] for t, _ in direct]  # drop the timing footer
        check(hits[0] == hits[1] and not direct[0][1], "MCP: a non-ASCII question is understood")
        mcp.tool("search_docs", ascii_request=True, query="broken \ud800 surrogate")  # must answer, not die
        text, err = mcp.tool("search_docs", query="taskflow", k=1)
        check(not mcp.crlf, "MCP: messages end with a plain newline on every platform")
        check(not err and "p." in text, "MCP: survives a malformed character in a question")
        mcp.close()
    except (EOFError, OSError, ValueError) as e:
        check(False, "MCP: non-ASCII and malformed questions", repr(e)[:120])

    cp1252_unsafe = next((r for r in rows if "─" in r[1]), special[0])
    r = subprocess.run([PYTHON, "-m", "docrag.cli", "read", str(cp1252_unsafe[0]), "--neighbors", "0"], cwd=ROOT,
                       env=env(), capture_output=True)
    try:
        ok = r.returncode == 0 and r.stdout.decode("utf-8").replace("\r\n", "\n").rstrip("\n").endswith(cp1252_unsafe[1].rstrip("\n"))
    except UnicodeDecodeError:
        ok = False
    check(ok, "CLI: redirected output is intact UTF-8")
    print(f"\n{'ALL PASSED' if not failures else 'FAILED: ' + '; '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
