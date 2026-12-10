"""Command line: rag index | search | read | docs | stats | eval | export | verify | apply-update | rollback | fetch-model"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

from . import config
from .stdio import force_utf8

MODEL_FILES = {  # Xenova ONNX export of BAAI/bge-small-en-v1.5 (MIT). Pinned by SHA-256.
    "model_quantized.onnx": ("onnx/model_quantized.onnx", "6c9c6101a956d62dfb5e7190c538226c0c5bb9cb27b651234b6df063ee7dbfe4"),
    "tokenizer.json": ("tokenizer.json", "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"),
    "config.json": ("config.json", "fa73f90bf92c8cace1fbcb709626306f2bdbc9ea3e5b5f94b440df9b6aa56350"),
}
MODEL_URL = "https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/main/"


def cmd_fetch_model(a):
    import hashlib
    config.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for name, (remote, sha) in MODEL_FILES.items():
        dst = config.MODEL_DIR / name
        if dst.exists() and hashlib.sha256(dst.read_bytes()).hexdigest() == sha:
            print(f"ok  {name}")
            continue
        print(f"get {name} ...")
        data = urllib.request.urlopen(MODEL_URL + remote, timeout=120).read()
        if hashlib.sha256(data).hexdigest() != sha:
            sys.exit(f"checksum mismatch for {name}")
        dst.write_bytes(data)
    print(f"model ready in {config.MODEL_DIR}")


def cmd_index(a):
    from .index import sync
    rep = sync(Path(a.docs), full=a.full, allow_empty=a.allow_empty, force=a.force)
    print(rep.summary())


def _engine():
    from .search import Engine
    return Engine()


def cmd_search(a):
    from .search import format_hits, timed_search
    eng = _engine()
    hits, ms = timed_search(eng, a.query, k=a.k, mode=a.mode, collection=a.collection, document=a.document)
    if a.json:
        print(json.dumps([h.__dict__ for h in hits], indent=1))
    else:
        txt = format_hits(hits, a.max_tokens)
        print(txt)
        from .search import est_tokens
        print(f"\n-- {a.mode}: {len(hits)} hits in {ms:.0f} ms (incl. model load on first query), ~{est_tokens(txt)} tokens",
              file=sys.stderr)


def cmd_read(a):
    from .search import format_hits
    print(format_hits(_engine().read(a.chunk_id, a.neighbors), max_tokens=10**6))


def cmd_docs(a):
    for d in _engine().documents(a.collection):
        print(f"{d['pages']:>5}p {d['n_chunks']:>5}c  {d['paths']}")


def cmd_stats(a):
    from .index import connect, get_meta
    con = connect(config.INDEX_PATH, readonly=True)
    q = lambda s: con.execute(s).fetchone()[0]
    size = config.INDEX_PATH.stat().st_size
    chars = q("SELECT sum(length(text)) FROM chunks")
    print(json.dumps({
        "index_path": str(config.INDEX_PATH.relative_to(config.ROOT)) if config.INDEX_PATH.is_relative_to(config.ROOT) else str(config.INDEX_PATH),
        "index_size_mb": round(size / 1e6, 1),
        "files": q("SELECT count(*) FROM files"),
        "documents": q("SELECT count(*) FROM documents"),
        "pages": q("SELECT sum(pages) FROM documents"),
        "chunks": q("SELECT count(*) FROM chunks"),
        "text_chars": chars,
        "text_tokens_est": int(chars / config.CHARS_PER_TOKEN),
        "avg_chunk_tokens_est": int(chars / max(1, q("SELECT count(*) FROM chunks")) / config.CHARS_PER_TOKEN),
        "model": get_meta(con, "model_name"),
        "model_fingerprint": get_meta(con, "model_fingerprint"),
        "schema_version": get_meta(con, "schema_version", "1"),
        "engine_version": __import__("docrag").__version__,
        "generation": get_meta(con, "generation"),
        "updated_at": get_meta(con, "updated_at"),
    }, indent=1))


def cmd_export(a):
    from .bundle import export
    out = export(Path(a.out) if a.out else None, index_only=a.index_only, run_eval=not a.no_eval, archive=a.archive)
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    ev = (m.get("evaluation") or {}).get("modes", {}).get("hybrid")
    print(f"exported {m['kind']} -> {out}")
    print(f"  index generation {m['index']['generation']}, {m['index']['documents']} documents, "
          f"{m['index']['chunks']} chunks, {m['index']['size'] / 1e6:.1f} MB, sha256 {m['index']['sha256'][:12]}")
    if ev:
        print(f"  evaluation (informational): hybrid hit@5 {ev['hit@5']:.0%}, MRR {ev['mrr@10']:.3f}")


def cmd_verify(a):
    from .bundle import verify
    ok, lines = verify()
    print("\n".join(lines))
    print("VERIFIED" if ok else "VERIFICATION FAILED")
    sys.exit(0 if ok else 1)


def cmd_apply_update(a):
    from .bundle import apply_update
    apply_update(Path(a.package), force=a.force)


def cmd_rollback(a):
    from .bundle import rollback
    rollback()


def cmd_eval(a):
    from .evaluate import run
    run(Path(a.file), k=a.k, out=Path(a.out) if a.out else None)


def main(argv=None):
    force_utf8()
    p = argparse.ArgumentParser(prog="rag", description="Local RAG over Informatica docs")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("index", help="incrementally sync the index with the documents folder")
    s.add_argument("--docs", default=str(config.DOCS_DIR))
    s.add_argument("--full", action="store_true", help="rebuild everything")
    s.add_argument("--allow-empty", action="store_true")
    s.add_argument("--force", action="store_true", help="allow removing more than half of the indexed documents")
    s.set_defaults(fn=cmd_index)

    s = sub.add_parser("search", help="search the index")
    s.add_argument("query")
    s.add_argument("-k", type=int, default=5)
    s.add_argument("--mode", default="hybrid", choices=["hybrid", "keyword", "semantic"])
    s.add_argument("--collection", help="filter by top-level folder, e.g. 'Master Data'")
    s.add_argument("--document", help="filter by file name / title substring")
    s.add_argument("--max-tokens", type=int, default=2500)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_search)

    s = sub.add_parser("read", help="show a chunk with its neighbours")
    s.add_argument("chunk_id", type=int)
    s.add_argument("--neighbors", type=int, default=1)
    s.set_defaults(fn=cmd_read)

    s = sub.add_parser("docs", help="list indexed documents")
    s.add_argument("--collection")
    s.set_defaults(fn=cmd_docs)

    sub.add_parser("stats", help="index statistics").set_defaults(fn=cmd_stats)

    s = sub.add_parser("eval", help="run the retrieval benchmark")
    s.add_argument("--file", default=str(config.ROOT / "eval" / "questions.jsonl"))
    s.add_argument("-k", type=int, default=10)
    s.add_argument("--out", default=str(config.ROOT / "eval" / "report.md"))
    s.set_defaults(fn=cmd_eval)

    s = sub.add_parser("export", help="export a runtime bundle, or an index-only update (--index-only)")
    s.add_argument("--out", help="output directory (default: dist/informatica-kb or dist/index-update-g<N>-<ts>)")
    s.add_argument("--index-only", action="store_true", help="only the index + manifest (for updates)")
    s.add_argument("--no-eval", action="store_true", help="skip the informational retrieval evaluation")
    s.add_argument("--archive", action="store_true", help="also write a .tar.gz next to the output directory")
    s.set_defaults(fn=cmd_export)

    sub.add_parser("verify", help="check checksums, model/index compatibility and index integrity").set_defaults(fn=cmd_verify)

    s = sub.add_parser("apply-update", help="validate and atomically install an index-update package")
    s.add_argument("package", help="directory of an exported index-update")
    s.add_argument("--force", action="store_true", help="allow installing an older generation")
    s.set_defaults(fn=cmd_apply_update)

    sub.add_parser("rollback", help="restore the index that was replaced by the last apply-update").set_defaults(fn=cmd_rollback)

    sub.add_parser("fetch-model", help="download the embedding model (one-time, needs internet)").set_defaults(fn=cmd_fetch_model)

    a = p.parse_args(argv)
    try:
        a.fn(a)
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
