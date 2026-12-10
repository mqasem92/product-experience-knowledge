"""Retrieval benchmark: keyword vs semantic vs hybrid on a labelled question set.

A hit is relevant when it comes from the expected document AND its page range overlaps the expected pages
(or matches an 'alt' location for content that is duplicated verbatim in two guides).
"""
from __future__ import annotations

import json
import statistics as st
import time
from pathlib import Path

from . import config
from .search import MODES, Engine, est_tokens, format_hits

KS = (1, 3, 5, 10)


def _targets(q: dict) -> list[tuple[str, int, int]]:
    return [(q["doc"], q["pages"][0], q["pages"][1])] + [tuple(a) for a in q.get("alt", [])]


def _relevant(hit, targets) -> bool:
    return any(hit.filename == d and hit.page_start <= p1 and hit.page_end >= p0 for d, p0, p1 in targets)


def _pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def run(path: Path, k: int = 10, out: Path | None = None, index_path: Path = config.INDEX_PATH,
        quiet: bool = False) -> dict:
    qs = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    eng = Engine(index_path)
    t = time.perf_counter()
    eng.warmup()
    warm_ms = (time.perf_counter() - t) * 1000

    results: dict[str, dict] = {}
    misses: dict[str, list] = {}
    for mode in MODES:
        rows = []
        for q in qs:
            t = time.perf_counter()
            hits = eng.search(q["q"], k=k, mode=mode)
            ms = (time.perf_counter() - t) * 1000
            tg = _targets(q)
            rank = next((i for i, h in enumerate(hits, 1) if _relevant(h, tg)), None)
            doc_rank = next((i for i, h in enumerate(hits, 1) if any(h.filename == d for d, _, _ in tg)), None)
            ctx = format_hits(hits[:5], max_tokens=10**6)
            rows.append({"type": q["type"], "rank": rank, "doc_rank": doc_rank, "ms": ms, "tokens": est_tokens(ctx)})
            if rank is None or rank > 5:
                misses.setdefault(mode, []).append((q["q"], rank, hits[0].filename if hits else "-",
                                                    hits[0].pages if hits else ""))
        results[mode] = _aggregate(rows)
        results[mode]["by_type"] = {t: _aggregate([r for r in rows if r["type"] == t])
                                    for t in sorted({r["type"] for r in rows})}

    report = _markdown(results, misses, len(qs), warm_ms, eng)
    eng.con.close()
    if not quiet:
        print(report)
    if out:
        out.write_text(report, encoding="utf-8")
        (out.with_suffix(".json")).write_text(json.dumps(results, indent=1), encoding="utf-8")
        print(f"\nreport written to {out}")
    return results


def summary(results: dict, n_questions: int) -> dict:
    """Compact, informational quality snapshot stored in export manifests (no pass/fail threshold)."""
    return {
        "note": "informational only; questions target the 2026-12 document set, so removed/changed "
                "documents lower the score without indicating an engine regression",
        "questions": n_questions,
        "modes": {m: {"hit@5": round(r["hit@5"], 3), "hit@10": round(r["hit@10"], 3),
                      "mrr@10": round(r["mrr@10"], 3), "p50_ms": round(r["p50_ms"], 1)}
                  for m, r in results.items()},
    }


def _aggregate(rows: list[dict]) -> dict:
    n = len(rows)
    agg = {f"hit@{k}": sum(1 for r in rows if r["rank"] and r["rank"] <= k) / n for k in KS}
    agg["mrr@10"] = sum(1 / r["rank"] for r in rows if r["rank"]) / n
    agg["doc_hit@5"] = sum(1 for r in rows if r["doc_rank"] and r["doc_rank"] <= 5) / n
    agg["p50_ms"] = st.median(r["ms"] for r in rows)
    agg["p95_ms"] = _pct([r["ms"] for r in rows], 95)
    agg["top5_tokens_avg"] = st.mean(r["tokens"] for r in rows)
    agg["n"] = n
    return agg


def _markdown(res, misses, n, warm_ms, eng) -> str:
    from .mcp_server import TOOLS
    L = [f"# Retrieval evaluation ({n} questions)", "",
         f"Index: {len(eng.ids)} chunks. Model warm-up (one-time per process): {warm_ms:.0f} ms. "
         f"Relevant = expected document AND overlapping page range.", "",
         "| mode | hit@1 | hit@3 | hit@5 | hit@10 | MRR@10 | doc hit@5 | p50 ms | p95 ms | top-5 context tokens |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for m, r in res.items():
        L.append(f"| {m} | {r['hit@1']:.0%} | {r['hit@3']:.0%} | {r['hit@5']:.0%} | {r['hit@10']:.0%} | "
                 f"{r['mrr@10']:.3f} | {r['doc_hit@5']:.0%} | {r['p50_ms']:.1f} | {r['p95_ms']:.1f} | "
                 f"{r['top5_tokens_avg']:.0f} |")
    L += ["", "## By question type (hit@5 / MRR@10)", "", "| mode | " +
          " | ".join(sorted(next(iter(res.values()))["by_type"])) + " |", "|---|---|---|"]
    for m, r in res.items():
        L.append(f"| {m} | " + " | ".join(f"{v['hit@5']:.0%} / {v['mrr@10']:.3f} (n={v['n']})"
                                          for _, v in sorted(r["by_type"].items())) + " |")
    schema_tokens = est_tokens(json.dumps(TOOLS))
    per_doc = [r[0] / config.CHARS_PER_TOKEN for r in
               eng.con.execute("SELECT sum(length(text)) FROM chunks GROUP BY doc_id")]
    doc_avg, doc_max, corpus = st.mean(per_doc), max(per_doc), sum(per_doc)
    L += ["", "## Token budget (estimates, ~3.5 chars/token)", "",
          f"- MCP tool definitions loaded into Claude's context: ~{schema_tokens} tokens (once per session)",
          f"- One hybrid search, top-5: ~{res['hybrid']['top5_tokens_avg']:.0f} tokens "
          f"(default cap 2500)",
          f"- For comparison, reading the source document instead: ~{doc_avg:,.0f} tokens on average "
          f"(largest {doc_max:,.0f}); whole corpus ~{corpus:,.0f} tokens",
          "- Ingestion uses 0 Claude tokens (local parsing + local embeddings).",
          "", "## Misses (relevant passage not in top 5)", ""]
    for m, ms in misses.items():
        L.append(f"### {m} ({len(ms)})")
        L += [f"- `{q}` -> rank {r or '>10'}; top-1: {f} {p}" for q, r, f, p in ms]
        L.append("")
    return "\n".join(L)
