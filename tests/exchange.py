"""Knowledge made on one computer and used on another, such as Windows and a Mac. Run by the platform check.

    python tests/exchange.py make <folder>     makes a package, and a knowledge base to be copied
    python tests/exchange.py use <folder>      uses what another computer made
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
QUESTION = "when should I cut back my flowers"
GUIDES = {"Roses & more/Über roses.md": "# Roses\n\nRoses need pruning in late winter. Café crème – “quoted” 日本語.\n",
          "tulips.md": "# Tulips\n\nPlant tulip bulbs in autumn, before the first frost comes.\n"}


def kb(home: Path, *args, code: int = 0) -> str:
    """As a user runs it: through uv, from some other folder."""
    done = subprocess.run(["uv", "run", "--quiet", "--no-sync", "--project", str(PROJECT), "kb", *map(str, args)],
                          env={**os.environ, "KB_HOME": str(home)}, cwd=home.parent, capture_output=True, encoding="utf-8")
    assert done.returncode == code, done.stdout + done.stderr
    return done.stdout + done.stderr


def make(folder: Path) -> None:
    home = folder / "copied"
    home.mkdir(parents=True)
    kb(home, "create", "garden")
    for name, text in GUIDES.items():
        path = home / "garden" / "documents" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    kb(home, "sync", "garden")
    kb(home, "export", "garden", "--to", folder)
    (folder / "reference.txt").write_text(first(home)["reference"], encoding="utf-8")


def first(home: Path) -> dict:
    found = json.loads(kb(home, "search", QUESTION, "--in", "garden", "--mode", "semantic", "--json"))
    return found["results"][0]["passages"][0]


def use(folder: Path) -> None:
    # the package
    installed = folder / "a folder with spaces" / "knowledge"
    installed.mkdir(parents=True)
    kb(installed, "install", (folder / "garden-v1.kb.zip").resolve())
    passage = first(installed)
    assert "pruning" in passage["text"] and "Café crème – “quoted” 日本語" in passage["text"]
    assert passage["reference"] == (folder / "reference.txt").read_text(encoding="utf-8")
    assert "No problems found" in kb(installed, "doctor")

    # the copied folder: nothing to do, and what is added later is indexed alone
    copied = folder / "copied"
    assert "up to date" in kb(copied, "sync", "garden")
    (copied / "garden" / "documents" / "ferns.md").write_text("# Ferns\n\nFerns grow in damp and dark corners.\n", encoding="utf-8")
    assert "1 passages indexed" in kb(copied, "sync", "garden")
    assert first(copied)["reference"] == passage["reference"]

    # the server, exactly as .mcp.json starts it
    server = json.loads((PROJECT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["product-knowledge"]
    args = [a.replace("${CLAUDE_PROJECT_DIR:-.}", str(PROJECT)) for a in server["args"]]
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "search_knowledge", "arguments": {"query": QUESTION, "knowledge_bases": ["garden"]}}}
    done = subprocess.run([shutil.which(server["command"]), *args], input=json.dumps(call) + "\n", capture_output=True,
                          encoding="utf-8", env={**os.environ, "KB_HOME": str(installed)}, timeout=120)
    assert "pruning" in json.loads(done.stdout)["result"]["content"][0]["text"], done.stderr


if __name__ == "__main__":
    {"make": make, "use": use}[sys.argv[1]](Path(sys.argv[2]).resolve())
    print(sys.argv[1], "ok")
