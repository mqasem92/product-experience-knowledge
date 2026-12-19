# Development

## Layout

| Path | Holds |
|---|---|
| `src/knowledge_engine/indexing/` | Index format, references, embedding model and its download |
| `src/knowledge_engine/sources/` | Finding documents: `folder.py`; `pages.py` for the web, with `web.py` (all downloading), `llms_txt.py` and `html.py` |
| `src/knowledge_engine/parsing/` | Reading documents: one module per file format |
| `src/knowledge_engine/syncing/` | Bringing the index up to date |
| `src/knowledge_engine/lifecycle/` | Knowledge bases, versions, packages, health checks |
| `src/knowledge_engine/retrieval/` | Search in one (`search.py`) and several (`library.py`) knowledge bases, result formatting |
| `src/knowledge_engine/evaluation/` | Search quality measurement |
| `src/knowledge_engine/interfaces/` | The `kb` command and the MCP server |
| `tests/` | `unit`, `integration`, and `acceptance` (needs the real knowledge base) |

The rest of the project: [PROJECT-STRUCTURE.md](PROJECT-STRUCTURE.md). **When work counts as done**, documentation
included: [CLAUDE.md](../CLAUDE.md#definition-of-done-permanent-for-every-phase-and-every-change).

## Rules

`tests/unit/test_design_rules.py` enforces these:

1. No product names in engine code.
2. Packages depend in one direction: `interfaces` → `syncing` → `evaluation` → `retrieval` → `lifecycle` → `indexing`.
   `sources` and `parsing` use no other package. A new package must be added to the rule.
3. No network access, except in `model_download.py` and `sources/web.py`.
4. Only `settings.py` reads environment variables.

By convention:

- Raise `KnowledgeError(problem, hint)` for anything a user can act on. The command line shows it without a traceback.
- Always name the encoding when reading or writing text. Windows does not default to UTF-8.
- Never change a published version.
- When a parser would give different passages for the same file, change its `VERSION`. The next sync then reads those
  documents again, and reuses the vectors of passages that stayed the same.

## Tests

```
uv run --no-sync python -m pytest                    everything; about two minutes
uv run --no-sync python -m pytest -m "not acceptance"   without the real knowledge base
```

Web sources are tested against a small site on this computer; no test needs the internet. Tests use small invented knowledge bases (`tests/helpers.py`). Acceptance tests compare Informatica with the
results frozen before the conversion, and are skipped where its index is missing. Once a sync publishes a newer version,
the exact comparison is skipped too, and the quality test remains.

### Informatica acceptance limits

Informatica's test questions each record an `area`, and `tests/acceptance/test_informatica_baseline.py` sets limits per
group. Consumers read the top 5 passages, so answerable groups are judged on the top 5. A limit guards against a real
loss, not against noise: one question is worth 1 point in the first group and 3 to 5 in the smaller ones.

| Group | Areas | Limit | Measured 2026-12-19, version 4 | Why this limit |
|---|---|---|---|---|
| Original | `original` (79) | top 5 ≥ 91% | 92% | Decided: version 4 reaches 92% once the expected answers are corrected |
| New areas | connectors, application integration, API Center, B2B, PowerCenter modernization, data quality, profiling, validation, Business 360, catalog (38) | top 5 ≥ 80% | 84% | About one standard error (6 points) below the measurement |
| Two products, one search | `cross-service`, `cross-vendor` (31) | top 5 ≥ 60% | 68% | A guard against getting worse. The goal is 80% (B-22) |
| Parts of multi-search questions | `multi-search` (16) | top 5 ≥ 70% | 81% | A guard; each part is a search of its own |
| Off-topic | `off-topic` (16) | warned ≥ 90% | 100% | Unrelated questions must keep getting the hint |
| Close to the products | `near-miss` (49) | warned ≥ 40% | 51% | About one standard error below; the hint cannot tell similar products apart (KI-11) |
| Wrong warnings | all answerable (164) | ≤ 2% | 1.2% | A wrong hint can make an assistant refuse a right answer |

A **multi-search** question is stored as its parts, with the same `case`; the first part holds the whole question in
`case_question`. Parts about another product are in that knowledge base's own `evaluation.jsonl`. Off-topic questions
written after the cutoff was chosen carry `"set": "fresh-2026-12-19"`. Other knowledge bases have one limit for all
questions, in `test_search_quality.py`.

**Close Claude Code before `uv sync`, or before the first `uv run` after the version changes.** On Windows, uv cannot
replace programs in use. Without closing it: `uv run --no-sync python -m pytest`.

## Settings

| Variable | Default |
|---|---|
| `KB_HOME` | `knowledge-bases/` |
| `KB_MODEL` | `models/bge-small-en-v1.5/` |
| `KB_THREADS` | up to 8 |

## Other platforms

The workflow *Platform check* runs the tests on a clean Mac and a clean Windows computer at GitHub. Start it by hand,
before a release: `gh workflow run platform-check.yml`. It has no knowledge bases, because they are not in Git, so the
tests of search quality are skipped there. It then exchanges invented knowledge bases between the two computers, in both
directions (`tests/exchange.py`).

## Releases

1. Set the version in `pyproject.toml`, `src/knowledge_engine/__init__.py` and `uv.lock`, and complete `CHANGELOG.md`.
2. Run all tests here, and the platform check.
3. Commit, push, and tag: `git tag v1.0.0`, `git push --tags`.
4. Close Claude Code and run `uv sync`.

## The first engine

Removed in Phase 3. Its last state is the Git tag `legacy-docrag-0.2.1`, including the tool that converted Informatica.
