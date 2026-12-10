> **The first version of this project (`docrag`).** It still serves Claude Code and Product Experience Builder and is
> removed after Phase 3. For the current engine, start at the [README](../README.md).

# docrag — local RAG retrieval engine for Informatica documentation (PoC)

Fully local, offline retrieval over Informatica product PDFs, exposed to Claude Code as an MCP tool.
No API keys, no cloud services, no LLM tokens spent on ingestion.

```
documents/ (PDF, zip) ─► pypdfium2 text + PDF outline ─► section-aware chunks (~400 tokens)
                                                           │
                       index/docrag.sqlite  ◄──────────────┘  chunks + FTS5 (BM25) + bge-small vectors
                                │
              rag CLI ◄── search core (keyword | semantic | hybrid RRF) ──► MCP server ◄── Claude Code
```

## Setup (team members)

Prerequisite: [uv](https://docs.astral.sh/uv/) (`curl -LsSf https://astral.sh/uv/install.sh | sh`).

```bash
git clone https://github.com/mqasem92/product-experience-knowledge.git && cd product-experience-knowledge
uv sync              # one-time: installs Python 3.12 and the packages (needs internet once)
uv run rag fetch-model   # one-time: downloads the embedding model (34 MB, checksum verified)
# then restore documents/ and index/ from your backup, or put PDFs in documents/ and run: uv run rag index
claude           # open Claude Code here; approve the "informatica-docs" MCP server once if prompted
```

**Git holds code and documentation only.** Source PDFs, the index, the model and exported packages are kept out, so
back them up separately. After setup everything runs offline.

## Usage

In Claude Code just ask, e.g. *"How do I run a taskflow from a specific step?"*. Claude calls
`search_docs` and answers with `file p.N` citations (see `CLAUDE.md`).

CLI:

```bash
uv run rag search "configure proxy for the secure agent" [-k 5] [--mode hybrid|keyword|semantic]
                  [--collection "Master Data"] [--document C360] [--max-tokens 2500] [--json]
uv run rag read 1926 --neighbors 1      # expand a hit with surrounding chunks
uv run rag docs                          # list indexed documents
uv run rag stats                         # index size / counts
uv run rag index                         # incremental sync with documents/ (add/update/delete/dedupe)
uv run rag index --full                  # full rebuild (~2.5 min)
uv run rag eval                          # retrieval benchmark -> eval/report.md
uv run python scripts/test_incremental.py   # incremental indexing test-suite (scratch copy)

# integration with other projects (see docs/INTEGRATION.md)
uv run rag export [--archive]               # runtime bundle -> dist/informatica-kb/ (no PDFs, ~67 MB)
uv run rag export --index-only [--archive]  # index-only update -> dist/index-update-g<N>-<ts>/
uv run rag verify                           # checksums, model/index compatibility, DB integrity
uv run python scripts/test_bundle.py        # offline validation of the exported bundle (25 checks)
```

Consumers (e.g. Demo Factory) install the runtime bundle once and then only receive index updates
(`rag apply-update <pkg>`, atomic, verified, auto-reloaded by running MCP servers, `rag rollback`).
See **[docs/INTEGRATION.md](INTEGRATION.md)**.

### Adding / updating documents

Drop PDFs (or a zip of PDFs) anywhere under `documents/` — the top-level folder is used as the
`collection` filter — then run `uv run rag index`.

- Change detection: size + mtime (zip members: size + CRC), confirmed by SHA-256, so a fresh clone
  with new mtimes only re-hashes (~0.1 s) and re-indexes nothing.
- Identical files in several folders or inside zips are indexed once (all paths are kept).
- A sync that would remove more than half of the documents (e.g. an incomplete local `documents/`)
  is refused unless `--force`.
- A running MCP server picks up a re-indexed database automatically.

## Design decisions

| Concern | Choice | Why |
|---|---|---|
| PDF parsing | **pypdfium2** (Apache/BSD) | fast (~8 s for 7.8k pages), exposes the PDF outline; PyMuPDF rejected (AGPL) |
| Chunking | outline-driven sections, ≤1,800 chars, small sibling sections merged | every chunk carries an exact breadcrumb + PDF page range; boilerplate (TOC, preface, index, footers) dropped |
| Storage | one **SQLite** file (FTS5 + float16 vectors) | zero infrastructure, single portable file |
| Keyword | FTS5 BM25, porter stemming, `_` kept in tokens | exact identifiers like `SALESFORCE_MARKETING_CLOUD` stay searchable |
| Semantic | **bge-small-en-v1.5 int8 ONNX** (MIT, 34 MB), brute-force cosine | ~10k chunks → <2 ms; int8 vs fp32 cosine 0.9988, same speed, fits in git without LFS |
| Hybrid | Reciprocal Rank Fusion (k=60), keyword list ×2 when the query contains an identifier | best accuracy in the benchmark, no tuning needed |
| Reranker | **not used** | the remaining misses are label ambiguity or wording mismatches, not ranking noise; see eval |
| MCP | hand-written stdio JSON-RPC server (~150 lines) | no extra dependencies (official SDK pulls in ~15 packages) |
| Output | compact plain text, citation header per hit, token budget cap | cheaper than JSON; Claude can cite directly |

Pages are **physical PDF page numbers** (what a PDF viewer shows), not the printed page labels.

## Measured results (Apple M4 Max, 57 unique docs / 7,824 pages)

See `eval/report.md` for the full report.

| | |
|---|---|
| Full index build | 153 s (parse 8 s, embed 144 s), peak RAM 0.65 GB |
| Incremental | no-op 0.02 s · add doc 0.5 s · update doc 1.9 s · delete 0.2 s |
| Index size | 32.6 MB for 9,474 chunks (source PDFs: 262 MB) |
| Query latency (warm) | keyword 4 ms · semantic 2 ms · hybrid 7 ms (p50) |
| Cold start | CLI first query ~0.7 s; MCP server ready <0.5 s |
| Accuracy (79 labelled q) | hybrid hit@5 92%, hit@10 95%, MRR 0.77 · semantic 89% · keyword 84% |
| Context per search | ~2.2k tokens (top-5) vs ~68k for an average guide |

## Layout

```
src/docrag/   config · extract (PDF→chunks) · embed (ONNX) · index (SQLite + sync) · search · cli · mcp_server · evaluate
              compat (compatibility + integrity checks) · bundle (export / verify / apply-update / rollback)
index/        docrag.sqlite (not in Git)
models/       embedding model (not in Git)
eval/         questions.jsonl (ground truth), report.md
scripts/      baseline.py · test_encoding.py · test_incremental.py · test_bundle.py
patches/      fixes packaged for other projects
docs/         INTEGRATION.md (consumer setup + update workflow)
dist/         exported bundles (git-ignored)
.mcp.json     Claude Code MCP registration · CLAUDE.md  usage instructions for Claude
```
