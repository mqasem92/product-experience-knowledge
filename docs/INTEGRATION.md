# Informatica Knowledge Engine — integration guide

The Knowledge Base (KB) project owns the documents, indexing and incremental sync. Consumer projects
(e.g. INFA Demo Factory) only **consume** a prebuilt index through the bundled retrieval engine and its
MCP server. No PDFs, no indexing and no LLM tokens are needed on the consumer side.

## 1. Artifacts

| Artifact | Produced by (KB project) | Contents | Size | Used for |
|---|---|---|---|---|
| **Runtime bundle** | `uv run rag export` → `dist/informatica-kb/` | engine code, `pyproject.toml`, `uv.lock`, model, index, `manifest.json`, `.mcp.json`, this guide | ~67 MB | first install, engine or model changes |
| **Index update** | `uv run rag export --index-only` → `dist/index-update-g<N>-<ts>/` | `docrag.sqlite`, `manifest.json` | ~33 MB | every knowledge refresh |

Add `--archive` to either command to also get a `.tar.gz` for transfer (shared drive, release attachment…).

Runtime bundle layout:

```
informatica-kb/
  manifest.json            compatibility metadata + SHA-256 of every file
  pyproject.toml uv.lock .python-version
  src/docrag/*.py          retrieval engine, MCP server, CLI (~80 KB)
  models/bge-small-en-v1.5/  embedding model (34 MB, MIT)
  index/docrag.sqlite      knowledge index (the only file that changes on updates)
  .mcp.json  .gitignore  README.md (this guide)
```

### manifest.json

```jsonc
{
 "format": "docrag-bundle/1",
 "kind": "runtime-bundle",                // or "index-update"
 "created_at": "...",
 "engine": {"version": "0.2.0", "index_schema": "1"},
 "model":  {"name": "...", "fingerprint": "6c9c6101a956d62d", "files": {"model_quantized.onnx": "<sha256>", ...}},
 "evaluation": {"questions": 79, "modes": {"hybrid": {"hit@5": 0.92, "mrr@10": 0.768, ...}}, "note": "informational only"},
 "index":  {"file": "index/docrag.sqlite", "sha256": "...", "size": ..., "generation": 2, "updated_at": "...",
            "schema_version": "1", "model_fingerprint": "6c9c6101a956d62d", "documents": 57, "chunks": 9474},
 "files":  {"src/docrag/search.py": "<sha256>", ...}   // runtime bundle only
}
```

The evaluation block is **informational**: it records retrieval quality on the KB's labelled question set
at export time. No threshold is enforced (the questions target the current document set, so adding or
removing documents changes the score without meaning the engine got worse).

## 2. Compatibility rules

An engine serves an index only if **both** hold (checked when the engine opens the index, by `rag verify`
and by `rag apply-update`):

1. `index.schema_version` == the engine's `INDEX_SCHEMA_VERSION` (currently `1`)
2. `index.model_fingerprint` == SHA-256 prefix of the local `models/.../model_quantized.onnx`

Otherwise the engine refuses with an explicit error instead of returning wrong results.

| What changed in the KB | Ship | Consumer action |
|---|---|---|
| Documents added/updated/removed (normal case) | index update | `rag apply-update` |
| Embedding model or index schema | new runtime bundle | replace the bundle folder, `uv sync --frozen` |
| Engine code only | new runtime bundle | replace the bundle folder (keeps working with the same index) |

## 3. Consumer setup (one time)

Requirements: [uv](https://docs.astral.sh/uv/) and internet **once** (uv downloads Python 3.12, the 4
dependencies and the `hatchling` build tool). Afterwards everything runs offline. Tested on macOS arm64.

```bash
# 1. place the bundle in the consumer project, e.g. tools/informatica-kb/
mkdir -p tools && tar -xzf informatica-kb.tar.gz -C tools/     # or copy the informatica-kb/ folder

# 2. install the isolated environment (creates tools/informatica-kb/.venv, nothing else is touched)
uv sync --frozen --directory tools/informatica-kb

# 3. check it
uv run --frozen --directory tools/informatica-kb rag verify
uv run --frozen --directory tools/informatica-kb rag search "run a taskflow from a specific step" -k 3
```

Register the MCP server in the consumer project's `.mcp.json`:

```json
{
  "mcpServers": {
    "informatica-docs": {
      "command": "uv",
      "args": ["run", "--quiet", "--frozen", "--directory", "${CLAUDE_PROJECT_DIR:-.}/tools/informatica-kb", "rag-mcp"]
    }
  }
}
```

Optional, in the consumer's `.claude/settings.json` (no per-call permission prompts):

```json
{ "permissions": { "allow": ["mcp__informatica-docs__search_docs", "mcp__informatica-docs__read_chunk",
                             "mcp__informatica-docs__list_documents"] } }
```

Optional, in the consumer's `CLAUDE.md`:

> For Informatica/IDMC product questions use the `informatica-docs` MCP tools (`search_docs`, then
> `read_chunk` for more context). Answer from retrieved passages only and cite as `file p.N`.

Each user approves the project MCP server once when Claude Code first prompts for it.

Commit `tools/informatica-kb/` (its `.gitignore` excludes `.venv`, backups and staging files), or keep it
out of git and distribute it as an artifact — both work.

### MCP tools

| Tool | Parameters | Returns |
|---|---|---|
| `search_docs` | `query`, `k`=5 (≤15), `mode` hybrid\|keyword\|semantic, `collection`, `document`, `max_tokens`=2500 | passages headed `[n] file p.X-Y \| section \| id=N` |
| `read_chunk` | `chunk_id`, `neighbors`=1 (0–3) | the passage with its neighbours |
| `list_documents` | `collection` | indexed documents |

Tool definitions cost ~520 tokens per session; a top-5 search returns ~2.2k tokens.

## 4. Updating the knowledge (no reinstall, no re-indexing)

KB project:

```bash
uv run rag index                     # incremental sync of documents/
uv run rag export --index-only --archive
#   -> dist/index-update-g<N>-<ts>/ (+ .tar.gz): transfer it to the consumer
```

Consumer project:

```bash
uv run --frozen --directory tools/informatica-kb rag apply-update /path/to/index-update-g<N>-<ts>
uv run --frozen --directory tools/informatica-kb rag verify
```

`apply-update` refuses the package unless its SHA-256 and size match its manifest, its schema and model
fingerprint match the local runtime, the database passes integrity checks (SQLite + FTS + vectors), and it
is not older than the installed index (`--force` to downgrade). It then keeps the previous index as
`index/docrag.sqlite.bak`, swaps the new file in **atomically** and updates `manifest.json`.

Running MCP servers **reload automatically** on their next query (they watch the index file identity and
generation); no Claude Code restart is needed. If a replaced index were incompatible, the server keeps
serving the previous one and logs the reason.

Rollback to the previous index: `uv run --frozen --directory tools/informatica-kb rag rollback`.

Never copy a new `docrag.sqlite` over the live file by hand — use `apply-update` (atomic + verified).

## 5. Verification and troubleshooting

`rag verify` (read-only) checks every runtime file against the manifest, the index checksum, schema/model
compatibility and database integrity, and exits non-zero on failure.

| Symptom | Cause / fix |
|---|---|
| `index was built with embedding model X but the local model is Y` | index and model from different bundles: install the matching runtime bundle |
| `index schema N is not supported` | the index needs a newer engine: install the new runtime bundle |
| `N file(s) missing or modified` | bundle was edited or partially copied: re-copy the bundle |
| `index checksum differs from manifest` | index replaced without `apply-update`: re-apply the update package |
| `index file is locked (Windows)` | close Claude Code sessions using the server, retry |
| MCP server "failed to connect" | run `uv sync --frozen --directory tools/informatica-kb` once; check the `--directory` path |

## 6. Known limitations

- Tested on macOS arm64 only; Linux/Windows are expected to work (all dependencies ship wheels) but are
  unverified, as is the `${CLAUDE_PROJECT_DIR:-.}/subdir` form on other Claude Code versions.
- First setup needs internet (PyPI + Python download); fully air-gapped installs need a pre-filled uv cache.
- Retrieval imports the PDF parser module, so `pypdfium2` is installed although unused (deferred, ~10 MB).
- English-only embedding model; page numbers are physical PDF pages; token figures are estimates.
- One knowledge base per bundle; filtering by `collection` (top-level KB folder) and `document` name.
- Each Claude Code session starts its own MCP server process.
- Committing index updates into git grows history by ~33 MB per update (use LFS or artifact transfer).
