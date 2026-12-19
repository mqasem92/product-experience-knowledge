# Changelog

## Unreleased

- Informatica, version 4: 650 more guides, 707 in all (36,606 passages). New: data integration connectors,
  PowerCenter modernization, data validation, application integration, API Center, B2B Gateway, recipes, data profiling
  and data quality, Business 360 Console. Its description and aliases (IICS, CDI, CAI) say so. Package:
  `informatica-v4.kb.zip`, 51 MB.
- 17 April 2023 guides of the Data Integration Free & PayGo doc set were left out, in `knowledge-bases/informatica/excluded/`:
  they are older copies of current guides and outranked them (KI-18).
- Search quality on the test questions: 90% in the top 5 (was 92%), see KI-19.
- Informatica test questions: 52 new (38 for the new areas, 6 combining two products, 8 off-topic but close, such as
  MuleSoft and Apigee), 151 in all. Each records its `area`. Expected passages also accept the same text in another
  guide, and 4 questions accept a reviewed further answer, with the reason in `why`.
- Then 87 more: 31 joining two Informatica services or two vendors in one search, 10 questions needing several searches
  (stored as parts; 4 also have a part in MuleSoft's test questions), and 37 off-topic questions written to check the
  relevance cutoff. 229 Informatica test questions in all, each with its group in `area`.
- Informatica acceptance limits per group of questions instead of one for all; reasons in DEVELOPMENT.md.
- Informatica's "low relevance" cutoff is 0.72 (was 0.7), confirmed on questions written after it was chosen.
- Integration guide: a question with several parts gets one search per part.
- Known: Informatica searches take about 25 ms longer with version 4, and the speed acceptance test fails on a busy
  computer (KI-21).

## 1.0.0 (2026-12-11): Phase 6, first release

- Runs on Macs with Apple silicon. New guide: using Windows and a Mac.
- Fixed: in a copy of the project on a second computer, only the first package of a knowledge base could be installed.
- Integration guide: what else has to change in Product Experience Builder, and that `KB_HOME` needs a full path.
- Fixed: installing a package there changed `kb.json`, which could get in the way of `git pull`.
- Fixed: installing an older package could take a knowledge base back to that version. It is now refused, as documented.
- The integration guide is complete in itself: installation, several products, updates and compatibility.
- A quick start in the README. Commands in the documentation are the same everywhere and safe while Claude Code is open.
- Tests of the whole workflow, from documents to another project, and on clean computers at GitHub.
- From now on, the interfaces listed in the integration guide stay compatible in all 1.x releases.

## 1.0.0a5 (2026-12-11): Phase 5, documentation on the web

- `kb add <knowledge base> <address>`: an `llms.txt`, a sitemap or a page. It shows what is there; `--yes` approves it and
  `--exclude` leaves parts out. `kb sync` then downloads it and keeps it up to date, indexing only changed pages.
- Respects robots.txt, stays within the approved part of the site, and keeps what it downloaded.
- New knowledge base: MuleSoft, 4,140 documents from its website.
- `list_knowledge_bases` names the collections of a large knowledge base instead of its first documents.
- Keyword search is about three times faster, with the same results.
- Markdown: table cells with several paragraphs stay on one line; link lists under "See also" are left out.
- Corrected the folder name of Product Experience Builder, which was renamed.

## 1.0.0a4 (2026-12-10): Phase 4, packages

- `kb export`, `kb install` and `kb verify`: use a knowledge base on another computer or in another project. Packages hold
  data only, are checked before anything changes, and can be installed while Claude Code is open.
- A new edition of a guide keeps the references of the old one, wherever the text is the same.
- Replacing guides with their new editions no longer counts as removing them.
- Test questions stay valid when a guide is replaced by its next edition.
- `kb status --json` tells whether a knowledge base was `installed`.
- New document: package format. The integration guide now covers a separate installation.

## 1.0.0a3 (2026-12-10): Phase 3, one search server for all products

- New MCP server, `product-knowledge`, with `search_knowledge`, `read_passage` and `list_knowledge_bases`. It replaces
  `informatica-docs`.
- Searches one product or up to four at once, kept apart. It never guesses which product is meant.
- Claude Code sees a sync at once, without a second command or a restart.
- Results warn when the documentation may not cover a question.
- `kb search` can search several (`--in` may be repeated). `kb fetch-model` installs the embedding model.
- **Changed:** `kb search --json` and `kb read --json` now return an object instead of a list.
- **Moved:** Informatica's documents to `knowledge-bases/informatica/documents/`; the plan to `docs/planning/`.
- **Removed:** the first engine and the `rag` commands (Git tag `legacy-docrag-0.2.1`).
- New documents: MCP reference, integration guide, project structure, backlog.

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
