# Development

## Layout

| Path | Holds |
|---|---|
| `src/knowledge_engine/indexing/` | Index format, references, embedding model |
| `src/knowledge_engine/lifecycle/` | Knowledge bases, versions, health checks |
| `src/knowledge_engine/retrieval/` | Search and result formatting |
| `src/knowledge_engine/evaluation/` | Search quality measurement |
| `src/knowledge_engine/interfaces/` | The `kb` command |
| `src/knowledge_engine/migration.py` | Converts first-version indexes. Temporary |
| `src/docrag/`, `scripts/`, `eval/`, `legacy-bundle/` | The first version. Removed after Phase 3 |
| `tests/` | `unit`, `integration`, and `acceptance` (needs the real knowledge base) |

## Rules

`tests/unit/test_design_rules.py` enforces these:

1. No product names in engine code.
2. Packages depend in one direction: `interfaces` → `evaluation` → `retrieval` → `lifecycle` → `indexing`. A new
   package must be added to the rule.
3. No network access.
4. Only `settings.py` reads environment variables.

By convention:

- Raise `KnowledgeError(problem, hint)` for anything a user can act on. The command line shows it without a traceback.
- Always name the encoding when reading or writing text. Windows does not default to UTF-8.
- Never change a published version.

## Tests

```
uv run pytest                    everything; about 30 seconds
uv run pytest -m "not acceptance"   without the real knowledge base
```

Tests use small invented knowledge bases (`tests/helpers.py`). Acceptance tests compare the converted Informatica index
with the original, and are skipped where either is missing.

**Close Claude Code before `uv sync`, or before the first `uv run` after the version changes.** On Windows, uv cannot
replace programs in use. Without closing it: `uv run --no-sync python -m pytest`.

## Settings

| Variable | Default |
|---|---|
| `KB_HOME` | `knowledge-bases/` |
| `KB_MODEL` | `models/bge-small-en-v1.5/` |
| `KB_THREADS` | up to 8 |

## Converting a first-version index

`scripts/migrate_schema1.py` did this for Informatica. It only reads the old files, checks the copy before publishing,
and refuses to run twice.
