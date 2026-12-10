"""Turn a proof-of-concept index into a knowledge base. Run once per index; it refuses to run twice.

    python scripts/migrate_schema1.py <id> --title "..." --index index/docrag.sqlite --documents ../../documents
                                      --number 3 [--description "..."] [--alias "..."]... [--questions eval/questions.jsonl]

The old index, documents and questions are only read. `--documents` is relative to the new knowledge base's folder.
Also writes passage-id-map.json: {old passage number: new reference}.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from knowledge_engine import settings
from knowledge_engine.errors import KnowledgeError
from knowledge_engine.files import write_json
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase
from knowledge_engine.migration import convert, reference_map

SOURCE = "guides"


def convert_questions(old: Path, new: Path) -> int:
    lines = []
    for line in old.read_text(encoding="utf-8").splitlines():
        if line.strip():
            q = json.loads(line)
            expect = [{"document": q["doc"], "pages": q["pages"]}]
            expect += [{"document": doc, "pages": [first, last]} for doc, first, last in q.get("alt", [])]
            lines.append(json.dumps({"question": q["q"], "type": q["type"], "expect": expect}, ensure_ascii=False))
    new.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return len(lines)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("id")
    p.add_argument("--title", required=True)
    p.add_argument("--description", default="")
    p.add_argument("--alias", action="append", default=[])
    p.add_argument("--index", type=Path, required=True)
    p.add_argument("--documents", required=True)
    p.add_argument("--number", type=int, required=True, help="version number to publish as")
    p.add_argument("--questions", type=Path)
    a = p.parse_args()
    try:
        kb = KnowledgeBase.create(settings.home(), a.id, a.title, description=a.description, aliases=a.alias, sources=[
            {"id": SOURCE, "type": "folder", "label": "Product guides", "path": a.documents}])
        version = convert(a.index, kb, SOURCE, a.number)
        mapping = reference_map(version.index)
        write_json(kb.folder / "passage-id-map.json", mapping)
        n = convert_questions(a.questions, kb.questions) if a.questions else 0
    except KnowledgeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"{kb.id} version {version.number}: {version.info()['documents']} documents, {version.info()['passages']} passages, "
          f"{len(mapping)} references mapped, {n} questions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
