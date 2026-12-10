# Architecture

Describes what exists now (Phase 1). What comes next is in the [plan](../TARGET-ARCHITECTURE-AND-IMPLEMENTATION-PLAN.md).

## The main idea

The **engine** (`src/knowledge_engine/`) knows nothing about any product. Everything about a product is data, in its
**knowledge base** (`knowledge-bases/<id>/`). Adding a product must never need a code change. A test fails if a product
name appears in engine code.

```
knowledge-bases/informatica/
  kb.json               identity, description, sources               [Git]
  evaluation.jsonl      test questions                               [Git]
  passage-id-map.json   old passage numbers and their new references [Git]
  current.json          which version is live
  versions/3/           index.sqlite and info.json
```

`kb.json` holds an `id` (the readable name) and a `uid` (made once). An index records both, and the engine refuses an
index whose `uid` differs, so two knowledge bases with the same name are never mixed up.

## Index versions

A published version is never changed. Going live, or back, only rewrites `current.json`.

- **Nothing in use is replaced.** Windows refuses to replace an open file, which broke updates in the first version.
- **A failure is harmless.** A new version is built in a private `.candidate-…` folder and becomes visible only when
  complete. If going live fails, the previous version stays live.
- **Version numbers are never reused**, even after going back.
- **An open search follows along.** It checks `current.json` on each search. If the new version cannot be used, it
  says so once and keeps serving the one it has.

## Passage references

`informatica:1ee6eb9fbf-4d1d60583615` = knowledge base : document - passage.

- The document part comes from its source and its path or URL. The passage part comes from its text.
- The same text in the same document keeps its reference on every computer and after every rebuild.
- If the text was edited, the old reference says "has changed" and names the document. It never shows other text.
- Moving or renaming a file changes its references, because the path is part of them.
- **Old passage numbers still work** after the knowledge base name: `informatica:1926`. The index keeps them in
  `reference_aliases`, and `passage-id-map.json` lists them all.

## The index file (schema 2)

| Table | Holds |
|---|---|
| `meta` | Schema, knowledge base `id` and `uid`, version, embedding model fingerprint, vector size |
| `sources` | Where documents come from. Never a local path |
| `documents` | One row per distinct document: title, name or URL, content checksum |
| `document_locations` | Every place an identical document is found, and its collection |
| `passages` | Text, section, pages (PDF) or anchor (web), and stable reference |
| `vectors` | One half-precision vector per passage |
| `passages_fts` | Keyword index (FTS5) |
| `reference_aliases` | Older references that other projects still use |

Any change a reader would notice needs a new `SCHEMA_VERSION` (`indexing/store.py`).

## Search

1. **Keyword**: BM25, any word, section titles count double.
2. **Semantic**: the question becomes a vector and is compared with every passage. Exact, and fast at this size.
3. **Hybrid** (default): both lists of 50 combined by rank. Keyword counts double for questions with an exact name such
   as `MY_SETTING`, which vectors handle poorly.

Questions and passages must use the same embedding model, or semantic results would be silently wrong. The engine
compares fingerprints and refuses a mismatch. Keyword search still works.

## Decisions

| Decision | Reason |
|---|---|
| Convert Informatica's index, do not rebuild it | A rebuild gives slightly different vectors. A converted index can be proven identical |
| Never guess the knowledge base | A wrong guess gives a confident answer about the wrong product |
| `.mcp.json` uses `--no-sync` | Otherwise opening a second session after an update tries to replace a program in use, and Windows refuses |
| Documents stay in `documents/` until Phase 3 | The first engine still reads them there |
