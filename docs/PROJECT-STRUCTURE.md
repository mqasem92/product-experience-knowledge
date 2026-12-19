# Project structure

Every file has one place. If you add, move or remove something, update this page.

| Path | Holds | In Git |
|---|---|---|
| `README.md`, `CHANGELOG.md`, `CLAUDE.md` | Start here; what changed; instructions for Claude | yes |
| `docs/` | Documentation | yes |
| `docs/planning/` | The assessment and the approved plan. Records of decisions, not of how things work now | yes |
| `knowledge-bases/` | One folder per product | partly, see below |
| `src/knowledge_engine/` | The engine. Nothing about any product. Layout: [DEVELOPMENT.md](DEVELOPMENT.md) | yes |
| `tests/` | `unit`, `integration`, `acceptance`; `exchange.py` for the tests between computers | yes |
| `models/` | The embedding model; restored with `kb fetch-model` | only its README |
| `patches/` | Fixes prepared for other projects, waiting to be installed there | yes |
| `.github/` | The tests on other computers, started by hand | yes |
| `.mcp.json`, `.claude/` | How Claude Code starts the search server | yes |
| `pyproject.toml`, `uv.lock`, `.python-version` | Python setup | yes |
| `.venv/` | Installed Python packages; recreated with `uv sync` | no |
| `dist/` | Packages made with `kb export`; those may be deleted and made again | no |

## Every knowledge base looks the same

```
knowledge-bases/<name>/
  kb.json               what it is and where its documents come from      [Git]
  evaluation.jsonl      test questions (optional)                        [Git]
  documents/            the documents themselves                         back this up
  downloads/            kept pages of web sources; may be deleted
  excluded/             documents set aside on purpose, not read (optional) back this up
  versions/<n>/         index versions                                   back this up
  current.json          which version is live                            back this up
  sync-state.json       what the last sync learned; may be deleted
```

`kb create` makes this layout. One with only web sources has `downloads/` instead of `documents/`. One
installed from a package has the same, without `documents/` and `evaluation.jsonl`. A source may also be a folder elsewhere on the computer. Informatica additionally has
`passage-id-map.json` [Git]: the passage numbers of the first engine and what they are now, and `excluded/`: 17 April
2023 guides of the Data Integration Free & PayGo doc set, older copies of current guides (KI-18).

## Transitional

| Path | Why it is still here | Remove when |
|---|---|---|
| `dist/informatica-kb*.tar.gz` | Product Experience Builder's current package and its fix. **Keep**: they cannot be made again here | The Builder has moved to this engine |
| `dist/peb-integration-kit/` | Everything needed to move the Builder to this engine. Holds packages: never in Git | The same |
| `patches/builder-0.2.1/` | Instructions for that fix | The same |
| `tests/acceptance/informatica-baseline.json`, `passage-id-map.json` | Prove that the conversion changed nothing; the Builder's references need the map | The Builder has converted its references |

The first engine (`docrag`) is in Git under the tag `legacy-docrag-0.2.1`.
