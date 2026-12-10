# Informatica docs RAG (local PoC)

For any question about Informatica / IDMC products, use the `informatica-docs` MCP tools instead of
reading PDFs in `documents/` (a single guide is ~70k tokens; a search is ~2k).

- `search_docs(query, k=5)` — hybrid search by default. Use precise product terms. Narrow with
  `collection` (e.g. "Master Data") or `document` (e.g. "Taskflows", "C360") when the product is known.
  Use `mode="keyword"` for exact identifiers/error codes.
- `read_chunk(chunk_id, neighbors=1)` — expand a hit when more surrounding context is needed.
- Answer only from retrieved passages and cite as `file p.N`. If nothing relevant is found, say so.

Dev: `uv run rag index` (incremental sync) · `uv run rag eval` · `uv run python scripts/test_incremental.py`
Export for consumers: `uv run rag export [--index-only] --archive` · `uv run python scripts/test_bundle.py` (see docs/INTEGRATION.md)
