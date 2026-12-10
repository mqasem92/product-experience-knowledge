"""The kb command."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from dataclasses import asdict
from datetime import date
from pathlib import Path

from .. import __version__, settings
from ..errors import KnowledgeError
from ..files import read_json, sha256_file
from ..evaluation import benchmark
from ..indexing import model_download, store
from ..indexing.embedder import Embedder
from ..lifecycle import health, knowledge_base, packages, source_list
from ..retrieval.formatting import format_passages, format_results
from ..retrieval.library import Library
from ..retrieval.search import MODES, Searcher
from ..sources import WebSource, web_type
from ..syncing.sync import Report, sync as run_sync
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
    if s.attention:
        notes += f"  ({len(s.attention)} to look at: kb status {s.id})"
    checked = s.checked_at or s.synced_at
    synced = f"synced {_ago(checked)}" if checked else "never synced"
    return f"{s.id:<20} {version:<5} {s.documents:>6} documents {s.passages:>8} passages   {synced:<20} {state}{notes}"


def _ago(timestamp: str) -> str:
    days = (date.today() - date.fromisoformat(timestamp[:10])).days
    return {0: "today", 1: "yesterday"}.get(days, f"{days} days ago" if 0 < days < 60 else timestamp[:10])


def _mb(size: int) -> str:
    return f"{size / 1e6:.1f} MB"


def _details(kb: knowledge_base.KnowledgeBase, s: health.Status) -> None:
    print("\nInstalled from a package" if kb.installed else "\nSources")
    for source in kb.sources:
        print(f"  {source['id']:<16} {kb.source_path(source) if source['type'] == 'folder' else source.get('url', '')}")
    if not kb.sources and not kb.installed:
        print(f"  none; add one: kb add {kb.id} <folder>")
    numbers = kb.versions.numbers()
    if numbers:
        print(f"\nVersions ({_mb(s.bytes)})")
    for n in reversed(numbers):
        info = read_json(kb.versions.folder / str(n) / "info.json")
        print(f"  {n:<4} {info.get('published_at', '')[:16].replace('T', ' ')}  {info.get('documents', '?')} documents  "
              f"{info.get('reason', '')}{'   <- live' if n == s.version else ''}")
    if s.attention:
        print("\nTo look at")
        print("\n".join(f"  - {a}" for a in s.attention))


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
        if a.knowledge_base and not s.problems:
            _details(knowledge_base.get(s.id), s)
    return 1 if any(s.problems for s in statuses) else 0


def search(a) -> int:
    library = Library(Embedder())
    results = library.search(library.choose(a.question, a.kb), a.question, k=a.k, mode=a.mode, collection=a.collection,
                             document=a.document)
    if a.json:
        _json({"question": a.question, "results": [
            {"knowledge_base": r.id, "title": r.title, "version": r.found.version if r.found else None,
             "low_relevance": bool(r.found and r.found.low_relevance), "error": r.error or None,
             "passages": _passages(r.found.passages if r.found else [])} for r in results]})
    else:
        print(format_results(results, a.max_tokens))
    return 1 if any(r.error for r in results) else 0


def _passages(passages) -> list[dict]:
    return [{"citation": p.citation, **asdict(p)} for p in passages]


def read(a) -> int:
    found = Library(Embedder()).read(a.reference, a.neighbors)
    if a.json:
        _json({"reference": a.reference, "passages": _passages(found)})
    else:
        print(format_passages(found, max_tokens=10**6))
    return 0


def test(a) -> int:
    kb = _choose(a.knowledge_base)
    questions = benchmark.load_questions(kb.questions)
    searcher = Searcher(kb)
    results, warned = benchmark.run(searcher, questions), benchmark.warnings(searcher, questions)
    answerable = sum(1 for q in questions if q.expect)
    if a.json:
        _json({"knowledge_base": kb.id, "version": searcher.version, "questions": answerable, "modes": results,
               "relevance_warnings": warned})
        return 0
    print(f"{kb.title}: {answerable} questions\n")
    print(f"{'mode':<10}{'top 1':>7}{'top 5':>7}{'top 10':>8}{'MRR':>7}{'median':>10}")
    for mode, r in results.items():
        print(f"{mode:<10}{r['hit@1']:>7.0%}{r['hit@5']:>7.0%}{r['hit@10']:>8.0%}{r['mrr']:>7.3f}{r['median_ms']:>7.1f} ms")
    if other := len(questions) - answerable:
        print(f"\nQuestions it cannot answer: warned about {len(warned['warned'])} of {other}")
    print(f"Wrong warnings: {len(warned['wrongly_warned'])} of {answerable}")
    if missed := results["hybrid"]["missed"]:
        print("\nNot in the top 5 (hybrid):\n" + "\n".join(f"  - {q}" for q in missed))
    return 0


# ------------------------------------------------------------------ keeping it up to date
def create(a) -> int:
    kb = knowledge_base.KnowledgeBase.create(
        settings.home(), a.knowledge_base, a.title or a.knowledge_base.replace("-", " ").title(),
        description=a.description, aliases=a.alias,
        sources=[{"id": "documents", "type": "folder", "label": "Documents", "path": "documents"}])
    documents = kb.folder / "documents"
    documents.mkdir(exist_ok=True)
    print(f"Created {kb.id!r}. Put its documents (PDF, Markdown, or zips of them) in:\n  {documents}\n"
          f"or add a folder: kb add {kb.id} <folder>\nThen: kb sync {kb.id}")
    return 0


def add(a) -> int:
    kb = knowledge_base.get(a.knowledge_base)
    if "://" in a.source:
        return _add_web(a, kb)
    if a.exclude or a.yes:
        raise KnowledgeError("--exclude and --yes are for addresses on the web")
    with kb.lock():
        source = source_list.add_folder(kb, Path(a.source), a.label)
    print(f"Added source {source['id']!r} to {kb.id!r}. Now run: kb sync {kb.id}")
    return 0


def _add_web(a, kb) -> int:
    """Shows what is there. Only with --yes is it added: it is the user who approves a source."""
    kind, progress = web_type(a.source), _Progress()
    source = WebSource({"id": "preview", "type": kind, "url": a.source, "exclude": a.exclude}, kb.folder, progress)
    try:
        found = source.survey()
        signals = source.web.robots(a.source).signals
    finally:
        progress.finish()
        source.web.discard()
    pages = found.pages
    if not pages:
        raise KnowledgeError(f"{a.source} lists no pages that can be used")
    sizes: dict[str, int] = {}
    for p in pages:
        sizes[p.collection or "(no collection)"] = sizes.get(p.collection or "(no collection)", 0) + 1
    print(f"{a.source}\n  {len(pages)} pages in {len(sizes)} collections")
    print("\n".join(f"    {n:>5}  {name}" for name, n in sorted(sizes.items(), key=lambda x: (-x[1], x[0]))[:_SHOWN]))
    if len(sizes) > _SHOWN:
        print(f"           ... and {len(sizes) - _SHOWN} more")
    print(f"  Left out: {found.excluded} links by --exclude, {found.outside} links outside {source.web.boundary}")
    print("  About use by AI, the site says: " + (", ".join(f"{k}={v}" for k, v in signals.items()) or "nothing"))
    for w in found.warnings[:5]:
        print(f"  Note: {w}")
    if not a.yes:
        print("Nothing was added. To approve it, run the same command with --yes")
        return 0
    with kb.lock():
        entry = source_list.add_web(kb, a.source, kind, a.label, a.exclude, len(pages) + max(50, len(pages) // 4))
    print(f"Added source {entry['id']!r} to {kb.id!r}. New pages will be included, up to {entry['max_pages']} in all.\n"
          f"Now run: kb sync {kb.id}")
    return 0


def remove(a) -> int:
    kb = knowledge_base.get(a.knowledge_base)
    with kb.lock():
        source_list.remove(kb, a.source)
    print(f"Removed source {a.source!r}. Your files are untouched.\n"
          + (f"Its documents can be found until you run: kb sync {kb.id}" if kb.sources else
             f"{kb.id!r} has no sources left; its documents can still be found. Add another: kb add {kb.id} <folder>"))
    return 0


class _Progress:
    """One line that updates itself; silent when the output is not a screen."""

    def __init__(self):
        self.shown, self.start, self.stage = 0.0, 0.0, ""

    def __call__(self, what: str, done: int, total: int) -> None:
        now = time.monotonic()
        if what != self.stage:
            self.stage, self.start = what, now
        if not sys.stderr.isatty() or (now - self.shown < 0.2 and done < total):
            return
        self.shown = now
        left = (now - self.start) / done * (total - done)
        remaining = f", about {left / 60:.0f} min left" if left > 90 else ""
        unit = {"reading": f"Reading documents {done}/{total}", "embedding": f"Indexing passages {done}/{total}",
                "listing": f"Reading lists of pages {done}/{total}", "downloading": f"Downloading pages {done}/{total}"}
        print(f"\r{unit.get(what, 'Checking search quality')}{remaining}".ljust(60), end="", file=sys.stderr, flush=True)

    def finish(self) -> None:
        if self.shown:
            print("\r" + " " * 60 + "\r", end="", file=sys.stderr, flush=True)


_SHOWN = 15


def _print_report(r: Report) -> None:
    for title, names in (("Added", r.added), ("Changed", r.changed), ("Moved", r.moved),
                         ("Replaced by a newer edition", r.replaced), ("Removed", r.removed),
                         ("Copies of documents already there", r.duplicates), ("Could not be read", r.failed),
                         ("Skipped: not PDF or Markdown", r.unsupported), ("Note", r.warnings)):
        if names:
            print(f"{title} ({len(names)})")
            print("\n".join(f"  {n}" for n in names[:_SHOWN]))
            if len(names) > _SHOWN:
                print(f"  ... and {len(names) - _SHOWN} more")
    changed = any((r.added, r.changed, r.moved, r.replaced, r.removed, r.duplicates))
    if r.preview:
        print("This is what a sync would do. Nothing was changed." if changed else "A sync would change nothing.")
    elif r.published:
        cost = f"{r.embedded} passages indexed, {r.reused} reused, " if r.embedded or r.reused else ""
        print(f"{r.knowledge_base} is now at version {r.version}: {r.documents} documents, {r.passages} passages "
              f"({cost}{r.seconds:.1f} s)")
        if total := r.references_kept + r.references_lost:
            print(f"References to replaced guides: {r.references_kept} of {total} still work"
                  + ("; the text of the others has changed" if r.references_lost else ""))
        if r.quality is not None:
            was = f" (was {r.quality_before:.0%})" if r.quality_before is not None else ""
            print(f"Search quality: {r.quality:.0%} of test questions answered in the top 5{was}")
        if r.versions_removed:
            print(f"Old versions removed: {', '.join(map(str, r.versions_removed))}")
        if r.versions_in_use:
            print(f"Still in use, removed next time: {', '.join(map(str, r.versions_in_use))}")
    elif r.version is None:
        print("There is nothing to index yet.")
    else:
        state = "has nothing new" if r.unreachable or r.failed or r.warnings else "is up to date"
        print(f"{r.knowledge_base} {state}: version {r.version}, {r.documents} documents ({r.seconds:.1f} s)")


def sync(a) -> int:
    progress = _Progress()
    try:
        r = run_sync(_choose(a.knowledge_base), Embedder(), preview=a.preview, accept_removals=a.accept_removals,
                     accept_lower_quality=a.accept_lower_quality, rebuild=a.rebuild, progress=progress)
    finally:
        progress.finish()
    if a.json:
        _json(r.as_dict())
    else:
        _print_report(r)
    return 1 if r.unreachable else 0


def rollback(a) -> int:
    kb = knowledge_base.get(a.knowledge_base)
    with kb.lock():
        if a.to is None:
            lineage = kb.versions.lineage()
            if len(lineage) < 2:
                raise KnowledgeError(f"{kb.id!r} has no earlier version")
        target = a.to if a.to is not None else lineage[1]
        con = store.open_readonly(kb.versions.folder / str(target) / "index.sqlite")
        try:
            store.check_identity(store.read_meta(con), kb.id, kb.uid)
            if problems := store.problems(con):
                raise KnowledgeError(f"version {target} cannot be used: {'; '.join(problems)}")
        finally:
            con.close()
        kb.versions.switch_to(target)
    print(f"{kb.id} is now at version {target}.\n" + (
          "Installing a newer package brings you forward again." if kb.installed else
          "Your documents have not changed, so the next sync brings their current content back."))
    return 0


def cleanup(a) -> int:
    kb = _choose(a.knowledge_base)
    if a.preview:
        numbers = kb.versions.removable(kb.keep_versions)
        print(f"Would remove versions: {', '.join(map(str, numbers))}" if numbers else "There is nothing to remove.")
        return 0
    with kb.lock():
        kb.versions.remove_unfinished()
        removed, in_use = kb.versions.clean_up(kb.keep_versions)
    print(f"Removed versions: {', '.join(map(str, removed))}" if removed else "Nothing was removed.")
    if in_use:
        print(f"Still in use, removed next time: {', '.join(map(str, in_use))}")
    return 0


# ------------------------------------------------------------------ packages
def export(a) -> int:
    kb = _choose(a.knowledge_base)
    package = packages.export(kb, Path(a.to) if a.to else settings.PROJECT / "dist", Embedder())
    size, checksum = package.stat().st_size, sha256_file(package)
    older = sorted(p.name for p in package.parent.glob(f"{kb.id}-v*{packages.ENDING}") if p != package)
    if a.json:
        _json({"package": str(package), "knowledge_base": kb.id, "version": kb.versions.current().number, "bytes": size,
               "sha256": checksum})
        return 0
    print(f"{package}  ({_mb(size)})\nSHA-256  {checksum}\n"
          "It holds the full text of the documents: pass it on only to people who may have them.")
    if older:
        print(f"Other packages there, which you may delete: {', '.join(older)}")
    return 0


def verify(a) -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        m = packages.verify(Path(a.package), Embedder(), Path(folder))
    if a.json:
        _json({"valid": True, "manifest": m})
    else:
        content = m.get("content", {})
        print(f"The package is valid: {m['knowledge_base']['id']}, version {m['version']['number']}, "
              f"{content.get('documents', '?')} documents, {content.get('passages', '?')} passages.")
    return 0


def install(a) -> int:
    r = packages.install(Path(a.package), settings.home(), Embedder())
    if a.json:
        _json(asdict(r))
    elif not r.changed:
        print(f"{r.id} is already at version {r.version}.")
    else:
        print(f"{r.id} is now at version {r.version}" + (
            f" (was {r.previous}). To go back: kb rollback {r.id} --to {r.previous}" if r.previous else "."))
    return 0


def fetch_model(a) -> int:
    downloaded = model_download.install(settings.model_dir())
    print(f"Downloaded: {', '.join(downloaded)}" if downloaded else "The embedding model is already installed.")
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

    def command(name, function, text):
        c = commands.add_parser(name, help=text, description=text)
        c.set_defaults(run=function)
        return c

    c = command("create", create, "Create a knowledge base.")
    c.add_argument("knowledge_base", help="a short name, such as my-product")
    c.add_argument("--title", help="the name people use")
    c.add_argument("--description", default="", help="what it covers; helps an assistant choose it")
    c.add_argument("--alias", action="append", default=[], help="another name for the product (may be repeated)")

    c = command("add", add, "Add documents to a knowledge base: a folder, or an address on the web.")
    c.add_argument("knowledge_base")
    c.add_argument("source", help="a folder; or the address of an llms.txt, a sitemap or a page")
    c.add_argument("--exclude", action="append", default=[], metavar="PART",
                   help="web: leave out addresses with this part, such as release-notes (may be repeated)")
    c.add_argument("--yes", action="store_true", help="web: approve what was shown")
    c.add_argument("--label", help="a name for it")

    c = command("remove", remove, "Remove a source from a knowledge base. Files are not deleted.")
    c.add_argument("knowledge_base")
    c.add_argument("source", help="as shown by: kb status <knowledge base>")

    c = command("sync", sync, "Bring a knowledge base up to date with its sources.")
    c.add_argument("knowledge_base", nargs="?")
    c.add_argument("--preview", action="store_true", help="show what would change, and change nothing")
    c.add_argument("--accept-removals", action="store_true", help="go on although many documents would be removed")
    c.add_argument("--accept-lower-quality", action="store_true", help="go on although search quality would drop")
    c.add_argument("--rebuild", action="store_true", help="read and index everything again (slow; rarely needed)")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    c = command("rollback", rollback, "Go back to the previous version of a knowledge base.")
    c.add_argument("knowledge_base")
    c.add_argument("--to", type=int, metavar="VERSION", help="go to this version instead")

    c = command("cleanup", cleanup, "Remove old versions. Every sync does this too.")
    c.add_argument("knowledge_base", nargs="?")
    c.add_argument("--preview", action="store_true", help="show what would be removed")

    c = command("status", status, "Show the knowledge bases and whether they are healthy.")
    c.add_argument("knowledge_base", nargs="?")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    c = command("search", search, "Search one or more knowledge bases.")
    c.add_argument("question")
    c.add_argument("--in", dest="kb", metavar="KB", action="append", default=[],
                   help="knowledge base (needed when there are several and the question names none; may be repeated)")
    c.add_argument("-k", type=int, default=5, help="results per knowledge base (default 5)")
    c.add_argument("--mode", choices=MODES, default="hybrid")
    c.add_argument("--collection", help="only documents whose collection contains this text")
    c.add_argument("--document", help="only documents whose name or title contains this text")
    c.add_argument("--max-tokens", type=int, default=0, help="output limit (default 2500, and 1500 for each further knowledge base)")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    c = command("read", read, "Show a passage by its reference.")
    c.add_argument("reference", help="from search results, after 'ref='")
    c.add_argument("--neighbors", type=int, default=0, help="also show this many passages before and after")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    c = command("test", test, "Measure retrieval quality with the knowledge base's own questions.")
    c.add_argument("knowledge_base", nargs="?")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    c = command("export", export, "Write a knowledge base to a package, for another computer or project.")
    c.add_argument("knowledge_base", nargs="?")
    c.add_argument("--to", metavar="FOLDER", help="where to put it (default: dist)")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    c = command("install", install, "Install a knowledge base from a package, or update it.")
    c.add_argument("package", help="a .kb.zip file")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    c = command("verify", verify, "Check a package without installing it.")
    c.add_argument("package", help="a .kb.zip file")
    c.add_argument("--json", action="store_true", help="machine-readable output")

    command("fetch-model", fetch_model, "Install the embedding model (once; needs the internet).")
    command("doctor", doctor, "Check the installation and every knowledge base thoroughly.")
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
    except KeyboardInterrupt:
        print("\nStopped. The knowledge base is as it was; finished work is reused next time.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
