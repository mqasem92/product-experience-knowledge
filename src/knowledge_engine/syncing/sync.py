"""Bring a knowledge base up to date with its sources.

Discover what the sources hold, compare it with the live index, and build the next version from a copy of it, working
only on what changed. Nothing is live until the new version is complete and checked, so a failure, or stopping the
program, at any point leaves the knowledge base as it was.

When in doubt, keep: a document that cannot be read keeps its last good content, and a document is removed only if its
source was listed completely.
"""
from __future__ import annotations

import hashlib
import shutil
import sqlite3
import time
from collections import defaultdict
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from ..errors import KnowledgeError
from ..evaluation import benchmark
from ..files import sha256_file
from ..indexing import store
from ..indexing.embedder import Embedder
from ..indexing.references import without_release
from ..lifecycle.knowledge_base import KnowledgeBase
from ..lifecycle.state import SyncState
from ..lifecycle.versions import Version
from ..parsing import ParsedDocument, ParseError, parse, parser_signature
from ..retrieval.search import Searcher
from ..sources import Item, open_source, remove_other_downloads
from . import changes
from .vectors import VectorCache

# More removals than this need confirmation: usually a folder is missing, not obsolete.
_MAX_REMOVED = 3
_MAX_REMOVED_SHARE = 0.25
_MAX_QUALITY_DROP = 0.05

Place = tuple[str, str]  # (source id, location): where a document is


class ConfirmationNeeded(KnowledgeError):
    """The sync stopped before changing anything. It goes on if the user confirms."""


@dataclass
class Report:
    knowledge_base: str
    preview: bool = False
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    moved: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)     # by the next edition of the same guide
    removed: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)   # new copies of a document that is indexed once
    failed: list[str] = field(default_factory=list)       # "file: reason"
    unsupported: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unreachable: list[str] = field(default_factory=list)  # sources
    parsed: int = 0                                       # documents read and divided into passages
    embedded: int = 0                                     # passages sent through the model
    reused: int = 0                                       # new passages whose vector was already known
    references_kept: int = 0                              # passages of replaced documents whose text is the same
    references_lost: int = 0
    quality: float | None = None                          # share of test questions answered in the top 5
    quality_before: float | None = None
    version: int | None = None                            # live after the sync
    published: bool = False
    versions_removed: list[int] = field(default_factory=list)
    versions_in_use: list[int] = field(default_factory=list)
    documents: int = 0
    passages: int = 0
    seconds: float = 0.0

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class _Existing:
    """A document in the live index."""
    id: int
    key: str
    media_type: str


def sync(kb: KnowledgeBase, embedder: Embedder, *, preview: bool = False, accept_removals: bool = False,
         accept_lower_quality: bool = False, rebuild: bool = False,
         progress: Callable[[str, int, int], None] = lambda what, done, total: None) -> Report:
    """`preview` changes nothing. `rebuild` reads and embeds everything again."""
    with nullcontext() if preview else kb.lock():
        run = _Sync(KnowledgeBase.load(kb.folder), embedder, preview, accept_removals, accept_lower_quality, rebuild, progress)
        try:
            return run.run()
        except (sqlite3.Error, OSError) as e:
            if run.report.published:
                raise KnowledgeError(f"version {run.report.version} of {kb.id!r} is live, but finishing up failed: {e}") from e
            raise KnowledgeError(f"the sync of {kb.id!r} failed: {e}", "nothing was changed; search works as before") from e
        finally:
            run.close()


class _Sync:
    def __init__(self, kb, embedder, preview, accept_removals, accept_lower_quality, rebuild, progress):
        self.kb, self.embedder, self.progress = kb, embedder, progress
        self.preview, self.rebuild = preview, rebuild
        self.accept_removals, self.accept_lower_quality = accept_removals, accept_lower_quality
        self.report = Report(kb.id, preview)
        self.state = SyncState.load(kb.folder)
        # the live index
        self.live: Version | None = None
        self.con: sqlite3.Connection | None = None
        self.meta: dict[str, str] = {}
        self.existing: dict[str, _Existing] = {}  # content sha256 -> document
        self.before: dict[Place, str] = {}        # place -> content sha256
        # the sources
        self.items: dict[Place, Item] = {}
        self.found: dict[Place, str] = {}         # content sha256 of every file that could be read
        self.failed: dict[Place, str] = {}        # reason
        self.incomplete: set[str] = set()         # sources that could not be listed completely
        # the result
        self.after: dict[Place, str] = {}         # what the index will hold
        self.replaced: dict[str, str] = {}        # content sha256 of a removed document -> of its next edition
        self.parsed: dict[str, ParsedDocument] = {}
        self.media_types: dict[str, str] = {}     # of the parsed ones

    def close(self) -> None:
        if self.con:
            self.con.close()

    def run(self) -> Report:
        start = time.perf_counter()
        if self.kb.installed:
            raise KnowledgeError(f"{self.kb.id!r} came in a package", "to update it: kb install <package>")
        if not self.kb.sources:
            raise KnowledgeError(f"{self.kb.id!r} has no sources", f"add one: kb add {self.kb.id} <folder>")
        if not self.preview:
            self.kb.versions.remove_unfinished()
        self._open_live()
        self._discover()
        self._find_next_editions()
        self._guard()
        if not self.preview:
            self._parse()
            self._find_next_editions()  # again, as some may have turned out to be unreadable
        self._describe()
        if not self.preview:
            if self._is_changed():
                self._publish()
            self._remember()
            remove_other_downloads(self.kb.folder, [s["id"] for s in self.kb.sources])
        self.report.seconds = time.perf_counter() - start
        return self.report

    # ------------------------------------------------------------ 1. what there is now
    def _open_live(self) -> None:
        self.live = self.kb.versions.current()
        if self.live is None:
            return
        try:
            self.con = store.open_readonly(self.live.index)
            self.meta = store.read_meta(self.con)
            store.check_identity(self.meta, self.kb.id, self.kb.uid)
            for r in self.con.execute("SELECT id, key, media_type, content_sha256 FROM documents"):
                self.existing[r["content_sha256"]] = _Existing(r["id"], r["key"], r["media_type"])
            self.before = store.read_locations(self.con)
        except (KnowledgeError, sqlite3.DatabaseError) as e:
            if not self.rebuild:
                raise KnowledgeError(f"version {self.live.number} of {self.kb.id!r} cannot be used: {e}",
                                     f"go back to the previous version: kb rollback {self.kb.id}\n"
                                     f"or make everything again: kb sync {self.kb.id} --rebuild") from e
            self.close()
            self.live, self.con, self.meta, self.existing, self.before = None, None, {}, {}, {}
        self.report.version = self.live.number if self.live else None
        if self.con:
            counts = store.counts(self.con)
            self.report.documents, self.report.passages = counts["documents"], counts["passages"]

    def _signature(self, media_type: str) -> str:
        return parser_signature(media_type, self.kb.parsing)

    # ------------------------------------------------------------ 2. what the sources hold
    def _discover(self) -> None:
        for source in self.kb.sources:
            try:
                discovery = open_source(source, self.kb.folder, self.progress).discover()
            except KnowledgeError as e:
                self.incomplete.add(source["id"])
                self.report.unreachable.append(source["id"])
                self.report.warnings.append(f"source {source['id']!r} was not checked: {e}")
                continue
            if not discovery.complete:
                self.incomplete.add(source["id"])
                self.report.warnings += discovery.warnings
                self.report.warnings.append(f"source {source['id']!r} could not be listed completely, "
                                            "so no document was removed from it")
            self.report.unsupported += discovery.unsupported
            for item in discovery.items:
                self._examine((source["id"], item.location), item)
        configured = {s["id"] for s in self.kb.sources}
        for place, sha in self.before.items():
            if place not in self.after and place[0] in self.incomplete & configured:
                self.after[place] = sha

    def _examine(self, place: Place, item: Item) -> None:
        sha = None if self.rebuild else self.state.sha256(*place, item.signature)
        if sha is None:
            try:
                sha = hashlib.sha256(item.read()).hexdigest()
            except Exception as e:  # locked, damaged or encrypted
                self._fail(place, f"cannot be opened ({e})")
                return
        self.items[place], self.found[place] = item, sha
        known = self.state.unreadable.get(sha)
        if known and not self.rebuild and sha not in self.existing and known[0] == self._signature(item.media_type):
            self._fail(place, known[1])
        else:
            self.after[place] = sha

    def _fail(self, place: Place, reason: str) -> None:
        """Keep what was there before, if anything."""
        self.failed[place] = reason
        if place in self.before:
            self.after[place] = self.before[place]
        else:
            self.after.pop(place, None)

    def _find_next_editions(self) -> None:
        """A guide that is gone, while one with the same name but for its release date is there, was replaced by it."""
        self.replaced = {}
        remaining, configured = set(self.after.values()), {s["id"] for s in self.kb.sources}

        def group(places) -> dict[tuple[str, str], set[str]]:
            groups = defaultdict(set)
            for place, content in places:
                if "://" not in place[1] and (name := without_release(place[1].rsplit("/", 1)[-1])):
                    groups[place[0], name].add(content)
            return groups

        gone = group((p, sha) for p, sha in self.before.items()
                     if p not in self.after and sha not in remaining and p[0] in configured)
        new = group((p, self.after.get(p) or self.found.get(p) or str(p)) for p in {*self.after, *self.failed})
        for guide, old in gone.items():
            if len(old) != 1 or len(new.get(guide, ())) != 1:
                continue  # none, or not clear which
            (old_sha,), (new_sha,) = old, new[guide]
            if new_sha in remaining:
                self.replaced[old_sha] = new_sha
            else:  # it cannot be read: keep the edition that can
                kept = [p for p, sha in self.before.items() if sha == old_sha]
                self.after |= {p: old_sha for p in kept if p not in self.after}
                self.report.warnings.append(f"{self._name(kept[0])} is kept, because its next edition could not be read")

    # ------------------------------------------------------------ 3. is it plausible?
    def _guard(self) -> None:
        remaining = set(self.after.values())
        for source_id in [s["id"] for s in self.kb.sources]:
            places = [p for p in self.before if p[0] == source_id]
            had = {self.before[p] for p in places}
            lost = {self.before[p] for p in places if p not in self.after} - remaining - set(self.replaced)
            if not lost or self.accept_removals:
                continue
            if lost == had or (len(lost) > _MAX_REMOVED and len(lost) > _MAX_REMOVED_SHARE * len(had)):
                message = f"this would remove {len(lost)} of {len(had)} documents from source {source_id!r}"
                hint = f"if that is right: kb sync {self.kb.id} --accept-removals"
                if not self.preview:
                    raise ConfirmationNeeded(f"{message}; nothing was changed", hint)
                self.report.warnings.append(f"{message}; {hint}")

    # ------------------------------------------------------------ 4. read what is new
    def _outdated(self) -> set[str]:
        """Documents that must be read again although they have not changed."""
        return {sha for sha, d in self.existing.items() if self.rebuild or (
            # not recorded: converted from the first version, whose parser gave the same passages
            self.meta.get(f"parser:{d.media_type}", self._signature(d.media_type)) != self._signature(d.media_type))}

    def _parse(self) -> None:
        outdated = self._outdated()
        places: dict[str, list[Place]] = defaultdict(list)
        for place, sha in self.after.items():
            if self.found.get(place) == sha and (sha not in self.existing or sha in outdated):
                places[sha].append(place)
        for n, (sha, where) in enumerate(places.items(), 1):
            self.progress("reading", n, len(places))
            item = self.items[self._main_place(where)]
            signature = self._signature(item.media_type)
            try:
                data = item.read()
                if hashlib.sha256(data).hexdigest() != sha:
                    for place in where:  # look at it again next time
                        self.found.pop(place)
                    raise ParseError("changed during the sync; sync again")
                self.media_types[sha] = item.media_type
                self.parsed[sha] = parse(data, item.name, item.media_type, self.kb.parsing)
            except Exception as e:
                reason = str(e) if isinstance(e, ParseError) else f"cannot be opened ({e})"
                if isinstance(e, ParseError) and where[0] in self.found:
                    self.state.unreadable[sha] = [signature, reason]
                for place in where:
                    self._fail(place, reason)
                    if sha in self.existing:
                        self.after[place] = sha
        self.report.parsed = len(self.parsed)

    # ------------------------------------------------------------ 5. what will change
    def _main_place(self, places: list[Place]) -> Place:
        """Where a new document that is found in several places is said to be. The same on every computer."""
        order = {s["id"]: i for i, s in enumerate(self.kb.sources)}
        return min(places, key=lambda p: (order.get(p[0], len(order)), "!/" in p[1], len(p[1]), p[1]))

    def _documents(self) -> dict[str, Place]:
        """Content sha256 -> main place. A document keeps the one it has for as long as it is there."""
        places: dict[str, list[Place]] = defaultdict(list)
        for place, sha in self.after.items():
            places[sha].append(place)
        return {sha: next((p for p in where if sha in self.existing and changes.key_of(p) == self.existing[sha].key),
                          None) or self._main_place(where) for sha, where in places.items()}

    def _name(self, place: Place) -> str:
        return place[1] if len(self.kb.sources) == 1 else f"{place[0]}: {place[1]}"

    def _describe(self) -> None:
        r, main = self.report, self._documents()
        remaining = set(self.after.values())
        old_places: dict[str, list[Place]] = defaultdict(list)
        for place, sha in self.before.items():
            old_places[sha].append(place)
        for place, sha in sorted(self.after.items()):
            if place in self.before:
                if self.before[place] != sha:
                    r.changed.append(self._name(place))
            elif sha in self.existing and not any(self.after.get(p) == sha for p in old_places[sha]):
                r.moved.append(f"{self._name(old_places[sha][0])} -> {self._name(place)}")
            elif sha in self.existing or main[sha] != place:
                r.duplicates.append(f"{self._name(place)} = {self._name(main[sha])}")
            elif sha not in self.replaced.values():
                r.added.append(self._name(place))
        for place, sha in sorted(self.before.items()):
            if place not in self.after and sha not in self.replaced and not (sha in remaining and all(p not in self.after for p in old_places[sha])):
                r.removed.append(self._name(place))
        r.replaced += sorted(f"{self._name(old_places[old][0])} -> {self._name(main[new])}" for old, new in self.replaced.items())
        for place, reason in sorted(self.failed.items()):
            kept = "; its earlier content is kept" if place in self.before else ""
            r.failed.append(f"{self._name(place)}: {reason}{kept}")

    def _all_vectors_again(self) -> bool:
        return self.live is not None and (self.rebuild or self.meta["model_fingerprint"] != self.embedder.fingerprint)

    def _is_changed(self) -> bool:
        return self.after != self.before or bool(self.parsed) or self._all_vectors_again()

    # ------------------------------------------------------------ 6. make the next version
    def _publish(self) -> None:
        versions = self.kb.versions
        number = versions.next_number()
        with versions.candidate() as folder:
            index = folder / "index.sqlite"
            if self.live:
                shutil.copyfile(self.live.index, index)
                con = store.open_candidate(index)
            else:
                con = store.create(index)
            try:
                store.upgrade(con)
                self._write(con, number)
                con.commit()
                if problems := store.problems(con, deep=True):
                    raise KnowledgeError("the new index failed its checks: " + "; ".join(problems),
                                         "nothing was changed; search works as before\n"
                                         f"if this happens again: kb sync {self.kb.id} --rebuild")
                store.compact(con)
                counts = store.counts(con)
            finally:
                con.close()
            quality = self._check_quality(Version(number, folder))
            versions.publish(folder, {"reason": self._reason(), **counts, **quality}, number)
        self.report.published, self.report.version = True, number
        self.report.documents, self.report.passages = counts["documents"], counts["passages"]
        VectorCache.delete(self.kb.folder)
        self.close()  # or Windows keeps the old version in use
        self.con = None
        self.report.versions_removed, self.report.versions_in_use = versions.clean_up(self.kb.keep_versions)

    def _reason(self) -> str:
        r = self.report
        what = {"replaced": r.replaced, "added": r.added, "changed": r.changed, "moved": r.moved, "removed": r.removed}
        return "sync: " + (", ".join(f"{len(v)} {k}" for k, v in what.items() if v) or
                           ("rebuilt" if self.rebuild else "updated"))

    def _write(self, con: sqlite3.Connection, number: int) -> None:
        documents = self._documents()
        keys = {sha: changes.key_of(place) for sha, place in documents.items()}
        for s in self.kb.sources:
            con.execute("INSERT INTO sources(id, type, label, url) VALUES (?, ?, ?, ?) ON CONFLICT(id) DO UPDATE "
                        "SET type = excluded.type, label = excluded.label, url = excluded.url",
                        (s["id"], s["type"], s.get("label", s["id"]), s.get("url")))

        old_passages = {sha: [r[0] for r in con.execute("SELECT key FROM passages WHERE document_id = ?",
                                                        (self.existing[sha].id,))] for sha in self.replaced}
        # The order matters: documents may exchange places, and keys are unique.
        moving = [sha for sha in documents if sha in self.existing and sha not in self.parsed
                  and self.existing[sha].key != keys[sha]]
        for sha in moving:
            changes.set_aside(con, self.existing[sha].id)
        for sha, d in self.existing.items():
            if sha not in documents or sha in self.parsed:
                changes.remove(con, d.id)
        for sha in moving:
            changes.move(con, self.existing[sha].id, self.existing[sha].key, documents[sha], keys[sha])
        for sha, parsed in self.parsed.items():
            if sha in documents:
                changes.add(con, parsed, self.media_types[sha], documents[sha], keys[sha], sha)

        for old, new in self.replaced.items():
            same = changes.succeed(con, self.existing[old].key, old_passages[old], keys[new])
            self.report.references_kept += same
            self.report.references_lost += len(old_passages[old]) - same

        collections = {p: i.collection for p, i in self.items.items()}
        changes.set_locations(con, self.after, collections)
        stale = {sha for sha in documents if all(p in self.failed for p, s in self.after.items() if s == sha)}
        con.execute("UPDATE documents SET status = 'current'")
        con.executemany("UPDATE documents SET status = 'stale' WHERE content_sha256 = ?", [(s,) for s in stale])
        con.execute("DELETE FROM sources WHERE id NOT IN (SELECT source_id FROM documents) "
                    f"AND id NOT IN ({','.join('?' * len(self.kb.sources))})", [s["id"] for s in self.kb.sources])
        self._write_vectors(con)

        media_types = [r[0] for r in con.execute("SELECT DISTINCT media_type FROM documents")]
        store.write_meta(con, schema_version=store.SCHEMA_VERSION, kb_id=self.kb.id, kb_uid=self.kb.uid, version=number,
                         model_name=self.embedder.name, model_fingerprint=self.embedder.fingerprint,
                         vector_dimension=self.embedder.dimension, synced_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                         **{f"parser:{m}": self._signature(m) for m in media_types})

    def _write_vectors(self, con: sqlite3.Connection) -> None:
        """Every passage without a vector gets one: if possible the one the same passage had before."""
        known: dict[tuple, bytes] = {}
        if self._all_vectors_again():
            con.execute("DELETE FROM vectors")
        rows = con.execute("SELECT p.id, p.title, p.section, p.text FROM passages p "
                           "LEFT JOIN vectors v ON v.passage_id = p.id WHERE v.passage_id IS NULL ORDER BY p.id").fetchall()
        if not rows:
            return
        if self.con and not self._all_vectors_again():
            known = {tuple(r)[:3]: r["v"] for r in self.con.execute(
                "SELECT p.title, p.section, p.text, v.v FROM passages p JOIN vectors v ON v.passage_id = p.id")}
        cache = VectorCache(self.kb.folder, self.embedder.fingerprint)
        try:
            for n, (passage_id, *passage) in enumerate(map(tuple, rows), 1):
                passage = tuple(passage)
                vector = known.get(passage) or cache.get(passage)
                if vector:
                    self.report.reused += 1
                else:
                    vector = self.embedder.embed_passage(*passage).astype(np.float16).tobytes()
                    cache.put(passage, vector)
                    self.report.embedded += 1
                con.execute("INSERT INTO vectors(passage_id, v) VALUES (?, ?)", (passage_id, vector))
                self.progress("embedding", n, len(rows))
        finally:
            cache.close()

    # ------------------------------------------------------------ 7. is it still good?
    def _check_quality(self, candidate: Version) -> dict:
        """Ask the knowledge base's own questions. A clear drop needs confirmation."""
        if not self.kb.questions.is_file():
            return {}
        try:
            questions = benchmark.load_questions(self.kb.questions)
        except KnowledgeError as e:
            self.report.warnings.append(f"search quality was not checked: {e}")
            return {}

        def measure(version: Version) -> float:
            searcher = Searcher(self.kb, self.embedder, version)
            try:
                return benchmark.run(searcher, questions, ("hybrid",))["hybrid"]["hit@5"]
            finally:
                searcher.close()

        asked = sha256_file(self.kb.questions)
        self.progress("testing", 1, 1)
        after = measure(candidate)
        before = None
        if self.live:
            try:
                recorded = self.live.info()
                before = recorded["quality"] if recorded.get("quality_questions") == asked else measure(self.live)
            except KnowledgeError:  # for example another model
                pass
        self.report.quality, self.report.quality_before = after, before
        if before is not None and before - after > _MAX_QUALITY_DROP and not self.accept_lower_quality:
            raise ConfirmationNeeded(
                f"search quality would drop from {before:.0%} to {after:.0%}; nothing was changed",
                f"to accept it: kb sync {self.kb.id} --accept-lower-quality")
        return {"quality": after, "quality_questions": asked}

    # ------------------------------------------------------------ 8. remember for next time
    def _remember(self) -> None:
        files: dict[str, dict[str, list[str]]] = {
            s: self.state.files.get(s, {}) for s in self.incomplete}
        for place, sha in self.found.items():
            files.setdefault(place[0], {})[place[1]] = [self.items[place].signature, sha]
        present = set(self.found.values())
        SyncState(time.strftime("%Y-%m-%dT%H:%M:%S"), files,
                  {sha: v for sha, v in self.state.unreadable.items() if sha in present},
                  [*self.report.warnings, *self.report.failed]).save(self.kb.folder)
