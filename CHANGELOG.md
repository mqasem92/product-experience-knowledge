# Changelog

## 1.0.0a2 (2026-12-10): Phase 2, reliable sync

- `kb sync` brings a knowledge base up to date, working only on what changed. `--preview` shows what it would do.
- `kb create`, `add` and `remove` manage knowledge bases and their folders. `kb rollback` and `cleanup` manage versions.
- Reads Markdown as well as PDF.
- A sync that fails or is interrupted changes nothing, and finished work is reused.
- Old versions are removed automatically; three are kept.
- References keep working when a file is renamed or moved.
- Indexing is about twice as fast.

## 1.0.0a1 (2026-12-10): Phase 1, foundation

- New product-independent engine, `knowledge_engine`, with the `kb` command: `status`, `search`, `read`, `test`, `doctor`.
- Knowledge bases with their own identity, and index versions that can be switched while in use.
- Informatica converted to index schema 2 as version 3, with identical search results.
- Stable passage references. Old passage numbers still work.
- Test suite (`pytest`).
- Fixed: after an update, opening a second Claude Code session could fail to start the search server on Windows.

## 0.2.1 (2026-12-10): Phase 0, protect

- Fixed: text with special characters crashed the search server or was damaged on Windows.

## 0.2.0

- Proof of concept (`docrag`).
