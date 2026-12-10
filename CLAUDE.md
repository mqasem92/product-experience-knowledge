# Knowledge Engine

Searches product documentation stored on this computer. One engine, any number of knowledge bases, one per product.

## Answering product questions

Use the `product-knowledge` MCP tools, not memory, and not the PDFs (one guide is ~70k tokens; a search ~2k).

- `search_knowledge(query, knowledge_bases)`: always name the product. For several products, name them all. If it is
  unclear which is meant, ask the user. Narrow with `document` or `collection`. For exact names and error codes:
  `mode="keyword"`.
- `read_passage(reference)`: more text around a result.
- Answer only from the passages and cite them as `file p.N` or URL. If they do not answer the question, or the result
  says "Low relevance" and the passages do not fit, say the documentation does not cover it.

## Everyday tasks

- Add or update documents: `uv run --no-sync kb sync <name> --preview`, then without `--preview`. No restart is needed.
- Documentation on the web: `kb add <name> <url>` shows what is there. **Never add `--yes` without asking the user.**
- Each knowledge base is synced on one computer only, today Windows. **On a Mac, do not sync without asking the user**: it
  would then refuse packages (`docs/TWO-COMPUTERS.md`).
- **Never pass `--accept-removals` or `--accept-lower-quality` without asking the user.**
- On Windows, while Claude Code is open, always use `uv run --no-sync`. Never run `uv sync` or plain `uv run`: they can
  break the running server. If `kb` is not found, use `python -m knowledge_engine.interfaces.cli` in its place.
- Other tasks: `docs/USER-GUIDE.md`.

## Changing this project

Read `docs/DEVELOPMENT.md` first. Tests: `uv run --no-sync python -m pytest`.

- **Never change Product Experience Builder** (`C:\dev\product-experience-builder`) from here. It is a separate project.
- Documents, indexes, models, credentials and temporary files never go into Git.

### Definition of Done: permanent, for every phase and every change

Work is not done until all of these are true:

1. **It works.** All tests pass, with tests for the new behavior, and Informatica search quality has not dropped.
2. **The documentation matches.** Update every document the change affects, in the same commit:

   | If this changed | Update |
   |---|---|
   | Anything a user sees or does | `docs/USER-GUIDE.md`, `README.md`, `docs/TROUBLESHOOTING.md` |
   | How it works, or why | `docs/ARCHITECTURE.md` |
   | Code layout, rules, tests | `docs/DEVELOPMENT.md` |
   | What is in a package, or how it is checked | `docs/PACKAGE-FORMAT.md` |
   | An MCP tool, argument or message | `docs/MCP-REFERENCE.md` |
   | A file or folder added, moved or removed | `docs/PROJECT-STRUCTURE.md` |
   | Anything other projects rely on | `docs/INTEGRATION-GUIDE.md`, marked *available* or *planned* |
   | Anything at all worth knowing | `CHANGELOG.md` |
   | A limitation found or fixed | `docs/KNOWN-ISSUES.md`; work for later in `docs/BACKLOG.md` |

   Describe only what exists. Mark plans as plans.
3. **The project is tidy.** Everything has one obvious place, listed in `docs/PROJECT-STRUCTURE.md`. All knowledge bases
   have the same layout. Obsolete and temporary files are gone, after checking that nothing needs them.
