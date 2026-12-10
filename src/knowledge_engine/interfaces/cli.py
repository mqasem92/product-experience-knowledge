"""The kb command."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from .. import __version__, settings
from ..errors import KnowledgeError
from ..evaluation import benchmark
from ..indexing import references
from ..indexing.embedder import Embedder
from ..lifecycle import health, knowledge_base
from ..retrieval.formatting import format_passages
from ..retrieval.search import MODES, Searcher
from .streams import use_utf8


def _choose(kb_id: str | None) -> knowledge_base.KnowledgeBase:
    """The named knowledge base, or the only one there is. Never a guess."""
    if kb_id:
        return knowledge_base.get(kb_id)
    available = knowledge_base.ids()
    if not available:
        raise KnowledgeError(f"there are no knowledge bases in {settings.home()}")
    if len(available) > 1:
        raise KnowledgeError("which knowledge base?", f"add one of: {', '.join(available)}")
    return knowledge_base.get(available[0])


def _json(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _line(s: health.Status) -> str:
    version = f"v{s.version}" if s.version else "-"
    state = "healthy" if not s.problems else "PROBLEM: " + "; ".join(s.problems)
    notes = f"  ({'; '.join(s.notes)})" if s.notes else ""
    synced = f"synced {s.synced_at[:10]}" if s.synced_at else "never synced"
    return f"{s.id:<20} {version:<5} {s.documents:>6} documents {s.passages:>8} passages   {synced:<18} {state}{notes}"


def status(a) -> int:
    if a.knowledge_base:
        knowledge_base.get(a.knowledge_base)
    statuses = [s for s in health.all_statuses(settings.home(), Embedder()) if a.knowledge_base in (None, s.id)]
    if a.json:
        _json([s.as_dict() for s in statuses])
    elif not statuses:
        print(f"There are no knowledge bases in {settings.home()}.")
    for s in [] if a.json else statuses:
        print(_line(s))
    return 1 if any(s.problems for s in statuses) else 0


def search(a) -> int:
    found = Searcher(_choose(a.kb)).search(a.question, a.k, a.mode, a.collection, a.document)
    if a.json:
        _json([{"citation": p.citation, **asdict(p)} for p in found])
    else:
        print(format_passages(found, a.max_tokens))
    return 0


def read(a) -> int:
    kb_id, local = references.split(a.reference)
    if not local:
        raise KnowledgeError(f"{a.reference!r} is not a passage reference", "copy one from search results, after 'ref='")
    found = Searcher(knowledge_base.get(kb_id)).read(local, a.neighbors)
    if a.json:
        _json([{"citation": p.citation, **asdict(p)} for p in found])
    else:
        print(format_passages(found, max_tokens=10**6))
    return 0


def test(a) -> int:
    kb = _choose(a.knowledge_base)
    questions = benchmark.load_questions(kb.questions)
    results = benchmark.run(Searcher(kb), questions)
    if a.json:
        _json({"knowledge_base": kb.id, "questions": len(questions), "modes": results})
        return 0
    print(f"{kb.title}: {len(questions)} questions\n")
    print(f"{'mode':<10}{'top 1':>7}{'top 5':>7}{'top 10':>8}{'MRR':>7}{'median':>10}")
    for mode, r in results.items():
        print(f"{mode:<10}{r['hit@1']:>7.0%}{r['hit@5']:>7.0%}{r['hit@10']:>8.0%}{r['mrr']:>7.3f}{r['median_ms']:>7.1f} ms")
    if missed := results["hybrid"]["missed"]:
        print("\nNot in the top 5 (hybrid):\n" + "\n".join(f"  - {q}" for q in missed))
    return 0


def doctor(a) -> int:
    print(f"engine            {__version__}, Python {sys.version.split()[0]}")
    print(f"knowledge bases   {settings.home()}")
    ok, embedder = True, Embedder()
    try:
        print(f"embedding model   {embedder.fingerprint}")
    except KnowledgeError as e:
        ok = False
        print(f"embedding model   PROBLEM: {e}\n                  {e.hint}")
    print()
    statuses = health.all_statuses(settings.home(), embedder, thorough=True)
    for s in statuses:
        print(_line(s))
        ok = ok and not s.problems
    if not statuses:
        print("No knowledge bases.")
    print("\nNo problems found." if ok else "\nProblems found.")
    return 0 if ok else 1


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="kb", description="Search and manage local knowledge bases.")
    p.add_argument("--version", action="version", version=f"kb {__version__}")
    commands = p.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, function, text):
        c = commands.add_parser(name, help=text, description=text)
        c.set_defaults(run=function)
        return c

    c = add("status", status, "Show the knowledge bases and whether they are healthy.")
    c.add_argument("knowledge_base", nargs="?")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    c = add("search", search, "Search a knowledge base.")
    c.add_argument("question")
    c.add_argument("--in", dest="kb", metavar="KB", help="knowledge base (needed when there is more than one)")
    c.add_argument("-k", type=int, default=5, help="number of results (default 5)")
    c.add_argument("--mode", choices=MODES, default="hybrid")
    c.add_argument("--collection", help="only documents whose collection contains this text")
    c.add_argument("--document", help="only documents whose name or title contains this text")
    c.add_argument("--max-tokens", type=int, default=2500, help="output limit (default 2500)")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    c = add("read", read, "Show a passage by its reference.")
    c.add_argument("reference", help="from search results, after 'ref='")
    c.add_argument("--neighbors", type=int, default=0, help="also show this many passages before and after")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    c = add("test", test, "Measure retrieval quality with the knowledge base's own questions.")
    c.add_argument("knowledge_base", nargs="?")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    add("doctor", doctor, "Check the installation and every knowledge base thoroughly.")
    return p


def main(argv: list[str] | None = None) -> int:
    """Exit codes: 0 success, 1 a problem (explained on stderr), 2 wrong usage."""
    use_utf8()
    a = _parser().parse_args(argv)
    try:
        return a.run(a)
    except KnowledgeError as e:
        print(f"error: {e}" + (f"\n{e.hint}" if e.hint else ""), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
