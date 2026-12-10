"""Freeze or check the retrieval baseline: the exact top-10 passages for every evaluation question and mode.

    python scripts/baseline.py capture eval/baseline/informatica-g2.json
    python scripts/baseline.py check   eval/baseline/informatica-g2.json

`check` exits 1 if any ranked list differs. Compare on the machine type that captured it: the quantized model gives
slightly different vectors on different processors, so semantic and hybrid order can differ across platforms.
"""
from __future__ import annotations

import hashlib
import json
import platform
import sys
from pathlib import Path

from docrag import __version__, config
from docrag.compat import index_summary, sha256_file
from docrag.search import MODES, Engine

K = 10


def content_sha256(engine: Engine) -> str:
    """Hash of everything retrieval depends on, independent of SQLite's file layout."""
    h = hashlib.sha256()
    for row in engine.con.execute(
            "SELECT c.id, d.sha256, c.ord, c.title, c.section, c.page_start, c.page_end, c.text, v.v FROM chunks c "
            "JOIN documents d ON d.id = c.doc_id JOIN vectors v ON v.chunk_id = c.id ORDER BY c.id"):
        h.update(repr(tuple(row)).encode("utf-8"))
    return h.hexdigest()


def rankings(engine: Engine) -> dict:
    lines = (config.ROOT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    questions = [json.loads(line)["q"] for line in lines if line.strip()]
    return {mode: {q: [h.chunk_id for h in engine.search(q, k=K, mode=mode)] for q in questions} for mode in MODES}


def main() -> int:
    action, path = sys.argv[1], Path(sys.argv[2])
    engine = Engine()
    content, now = content_sha256(engine), rankings(engine)
    if action == "capture":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "engine": __version__, "platform": platform.platform(), "python": platform.python_version(),
            "index": {**index_summary(config.INDEX_PATH), "file_sha256": sha256_file(config.INDEX_PATH),
                      "content_sha256": content},
            "k": K, "rankings": now}, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"captured {sum(len(v) for v in now.values())} ranked lists -> {path}")
        return 0
    base = json.loads(path.read_text(encoding="utf-8"))
    same_content = base["index"]["content_sha256"] == content
    differ = [(m, q) for m, qs in base["rankings"].items() for q, ids in qs.items() if now[m].get(q) != ids]
    total = sum(len(v) for v in base["rankings"].values())
    print(f"index content: {'identical' if same_content else 'DIFFERENT'}; "
          f"ranked lists identical: {total - len(differ)}/{total}")
    for mode, q in differ[:10]:
        print(f"  differs: {mode}: {q}")
    return 0 if same_content and not differ else 1


if __name__ == "__main__":
    sys.exit(main())
