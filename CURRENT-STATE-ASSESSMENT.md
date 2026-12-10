# Current-State Assessment: Knowledge Base PoC

Date: 2026-12-10. Phase: assessment only. No code, index, documents or configuration were changed. All experiments ran on scratch copies.

How to read the evidence labels:

| Label | Meaning |
|---|---|
| **[V]** | Verified: measured, executed or reproduced during this assessment |
| **[C]** | Established by reading the code, not executed |
| **[D]** | Claimed in project documentation, not re-verified |
| **[P]** | Proposal or judgement, for discussion |

Test machine: Windows 11, Intel i7-12700K, 32 GB RAM, Python 3.12.16, uv 0.13.13. The PoC was built and tested on a Mac (Apple M4 Max) [D].

---

## Executive summary

**The PoC is a sound retrieval engine for one set of PDF guides. It is not yet a multi-product engine, and it has a serious defect on Windows, where it now runs.**

- **What works.** 57 unique Informatica guides (7,824 pages) are held in a 32.6 MB index. Retrieval finds the right passage in the top 5 for 92% of 79 test questions. Median search time is 20 ms. Search runs offline.
- **Fix first.** The MCP server does not force UTF-8, so on Windows it corrupts special characters and **stops completely** when a result contains certain characters. 2 of the 79 test questions trigger this. The copy installed in Product Experience Builder has the same code. Updating an index while any session is using it also fails on Windows.
- **Nothing is protected by version control.** The project is not a Git repository.
- **Multi-product is blocked in three places:** ingestion reads only PDFs, packages do not say which product they belong to, and names are fixed to Informatica. A package for another product would be accepted over the Informatica index (reproduced).
- **Markdown documentation is feasible but needs a new ingestion path.** The search, embedding and storage core can largely stay.
- **There is a better source than the one you listed.** `docs.salesforce.com` publishes **MuleSoft, Tableau and Salesforce (including Data 360)** documentation in one format, with page lists, stable IDs and content hashes. One connector could serve all three products.

**Recommended direction [P]:** keep the retrieval core, separate the *engine* from the *knowledge bases*, and add source connectors that feed one common document format. The decisions needed from you are in [section 11](#11-decisions-and-questions).

---

## 1. Current architecture

### 1.1 Components

1,712 lines of Python in `src/docrag/`, plus two test scripts. Everything is in one package with no plug-in points.

| File | Responsibility | Reusable for other products? |
|---|---|---|
| `config.py` (33 lines) | Paths, model, chunk sizes, schema versions | Yes, but holds one KB's settings as global constants |
| `extract.py` (249) | Finds files, reads PDFs, splits into chunks | **PDF-only**, tuned to Informatica guides |
| `embed.py` (61) | Local embedding model | Yes |
| `index.py` (228) | SQLite schema, incremental sync | Mostly; calls the PDF parser directly (`index.py:178`) |
| `search.py` (259) | Keyword, semantic and hybrid search; output format | Yes; citations assume PDF pages |
| `compat.py` (131) | Compatibility and integrity checks | Yes |
| `bundle.py` (264) | Export, verify, update, rollback | Mostly; names fixed to Informatica |
| `mcp_server.py` (164) | MCP server (hand-written, no SDK) | Yes; name and descriptions fixed to Informatica |
| `cli.py` (195) | `rag` command | Yes |
| `evaluate.py` (127) | Retrieval benchmark | Yes; relevance is defined by PDF page |

Technologies: Python 3.12, SQLite with FTS5, ONNX Runtime, `bge-small-en-v1.5` (int8), pypdfium2, NumPy, `uv`. Four direct dependencies, **22 third-party packages installed** once transitive ones are counted [V].

### 1.2 End-to-end flow

```
documents/<collection>/*.pdf, *.zip
   │  extract.scan        find PDFs, including inside zips
   │  SHA-256             skip unchanged and duplicate files
   │  parse_pdf + _pack   text + PDF outline → chunks of up to 1,800 characters
   │  embed_passages      384-dimension vectors, local CPU
   ▼
index/docrag.sqlite       text + keyword index + vectors, one file
   ├─► rag CLI            search, read, docs, stats, eval
   ├─► rag-mcp            search_docs, read_chunk, list_documents
   └─► rag export         runtime bundle or index update → Product Experience Builder
```

### 1.3 Implementation status

| Capability | Status |
|---|---|
| PDF ingestion, incremental sync, hybrid search, CLI | **Implemented** [V] |
| MCP server | **Implemented, defective on Windows** [V] |
| Export, verify, checksums | **Implemented** [V] |
| `apply-update` and rollback | **Partial**: works when nothing is reading the index; fails on Windows otherwise [V]. The consumer reports that no update package has ever been applied there [D] |
| Retrieval benchmark | **Implemented**, informational only, Informatica-specific [V] |
| Automated tests | **Partial**: two scripts, neither finishes successfully on Windows [V] |
| Multiple products, Markdown or web sources, product/version metadata | **Missing** |
| OCR, table and image understanding, code-aware chunking | **Missing** |
| CI, unit tests, version control, package signing | **Missing** |

---

## 2. Ingestion and indexing

### 2.1 What it does

| Step | Behavior | Reference |
|---|---|---|
| Discovery | Recursive scan for `.pdf`, and `.pdf` inside `.zip`. The top folder becomes the `collection` | `extract.py:26` |
| Extraction | pypdfium2 text, sections from the PDF outline | `extract.py:119` |
| Cleaning | Removes footers, cover pages, table of contents, preface, index | `extract.py:63,146`, `config.py:33` |
| Chunking | Follows sections, up to 1,800 characters, merges small sections | `extract.py:213` |
| Metadata | Title, filename, path, collection, section, pages, date indexed | `index.py:14` |
| Embedding | Title + section + text, stored as float16 | `index.py:182` |

### 2.2 Incremental sync

| Case | Behavior | Verified |
|---|---|---|
| Nothing changed | 0.06 s | [V] |
| Only timestamps changed | Re-hashed, not re-indexed, 0.9 s | [V] |
| New document (12 pages) | 1.4 s | [V] |
| Changed document (60 pages) | Old version removed, new indexed, 7.4 s | [V] |
| Deleted document | Removed, 0.3 s | [V] |
| Exact duplicate file | Indexed once; all paths kept. Currently 64 files → 57 documents | [V] |
| Near-duplicate text | **Not detected.** 886 of 9,474 chunks (9%) repeat another chunk's text | [V] |

A change of any size re-embeds the whole document. This is acceptable for PDFs, but not for a large combined Markdown file.

### 2.3 Defects found

| # | Finding | Evidence |
|---|---|---|
| I-1 | **One unreadable PDF stops the whole sync.** If it replaced a good version, the good version has already been deleted from the index, and the generation number does not change | [V] `index.py:162-178` |
| I-2 | **`rag index --full` bypasses the mass-deletion guard.** Tables are dropped before the guard runs. With an incomplete folder, 57 documents became 1, without `--force`. A change of model or chunker version takes the same path | [V] `index.py:127-131` precedes `:155` |
| I-3 | **A full rebuild is destructive in place.** The live index is emptied first; an interruption leaves it partial | [C] `index.py:127-131` |
| I-4 | **Unsupported files are ignored silently.** Markdown next to a PDF is skipped with no message | [V] `extract.py:26` |
| I-5 | A corrupt zip produces a raw error trace | [V] |
| I-6 | A scanned PDF would be indexed with no text and no warning (none exist today) | [C] |
| I-7 | 631 chunks (6.7%) exceed the model's 512-token limit, so their endings are invisible to semantic search (2.4% of all tokens). Keyword search still covers them | [V] |

### 2.4 Informatica-specific assumptions

- Boilerplate section names and footer patterns (`config.py:33`, `extract.py:63`).
- The word "Informatica" is stripped from titles (`extract.py:115`).
- Release is present only inside filenames such as `October2026`; it is **not stored as metadata**. Guides from April 2023 to October 2026 rank as equals.
- Text reflow removes whitespace (`extract.py:78`), which would damage code such as DataWeave.

---

## 3. Retrieval intelligence

### 3.1 Search and ranking

- **Keyword:** SQLite BM25, section titles weighted double, any-word matching (`search.py:28,154`).
- **Semantic:** exact comparison against every vector in memory (`search.py:168`).
- **Hybrid (default):** Reciprocal Rank Fusion; keyword counts double when the query looks like an identifier (`search.py:179`).
- **Filters:** collection and document, by substring. **No product, version or date filter.**
- **Citations:** `file p.N | section | id`. No URL. Pages are physical PDF pages.
- **No re-ranker**, by deliberate choice [D].

### 3.2 Measured quality (79 questions)

| Mode | Top 1 | Top 3 | Top 5 | Top 10 | MRR@10 |
|---|---|---|---|---|---|
| **Hybrid** | 67% | 81% | **92%** | 96% | 0.772 |
| Keyword | 57% | 78% | 84% | 90% | 0.677 |
| Semantic | 70% | 82% | 89% | 92% | 0.771 |

[V] on Windows. The stored Mac report shows hybrid 66 / 85 / 92 / 95% and MRR 0.768. The small differences suggest that the quantized model is not numerically identical across processors.

Limits of this benchmark:
- All questions have an answer in the corpus. There are **no out-of-scope questions**.
- Uneven coverage: Master Data Management has 19% of the chunks but 6 of 79 questions.
- How the questions were written is not recorded, so possible bias toward this engine cannot be ruled out.

### 3.3 Retrieval gaps

| # | Finding | Evidence |
|---|---|---|
| R-1 | **No "not found" signal.** A pizza-recipe query and a MuleSoft DataWeave query both return confident-looking Informatica passages. Scores are not shown to the assistant. This gets worse with several products | [V] |
| R-2 | **English only.** An Arabic query gets no keyword results and irrelevant semantic ones | [V] |
| R-3 | `k` allows 15, but the default output budget shows about 6 | [V] `search.py:235` |
| R-4 | **Chunk IDs are not stable.** Re-indexing a document gives its chunks new IDs, and IDs can be reused. Product Experience Builder stores **206 chunk IDs** as sources in its `concepts.json` files | [V] 27% of IDs changed in a rebuild with identical content; `index.py:14` |

### 3.4 Interfaces and offline operation

Interfaces: MCP over stdio (3 tools, about 520 tokens [D]), the `rag` CLI, and Python. No HTTP service.

Search makes no network calls [C]. The internet is needed once, to install packages. I could not repeat the network-blocked test because it relies on a macOS-only tool.

### 3.5 Performance and scale

| Measure | Mac [D] | Windows [V] |
|---|---|---|
| Hybrid search, median / p95 | 6.5 / 8.7 ms | 20.2 / 26.0 ms |
| CLI cold search | ~0.7 s | 0.7 s |
| Full rebuild | 153 s | 703 s (11.7 min; embedding is 679 s of it). Other light work ran during part of this |

Vector comparison alone [V]: 10,000 chunks 2 ms, 60,000 chunks 7 ms, 200,000 chunks 29 ms and 307 MB of memory **per session**, because each session starts its own server.

**Search speed is not the near-term limit. Indexing time and per-session memory are.**

---

## 4. Packaging and distribution

### 4.1 Package types

| Package | Contents | Size | Used when |
|---|---|---|---|
| **Runtime bundle** `dist/informatica-kb[.tar.gz]` | Engine, model, index, manifest | 67.5 MB (37.5 MB compressed) | First install, or engine, model or schema change |
| **Index update** `dist/index-update-g<N>-<timestamp>[.tar.gz]` | Index, manifest | 32.6 MB | Every content refresh (always the full index, never a delta) |

### 4.2 Versioning and integrity

- **Manifest** `docrag-bundle/1`: engine version, schema version, model fingerprint, SHA-256 of every file, counts, evaluation summary (`bundle.py:114`).
- **Compatibility:** schema version and model fingerprint must match (`compat.py:68`).
- **Content version:** `generation`, a counter local to one index (currently 2).
- **Update safety:** checksums, integrity check, older-generation refusal, backup, atomic swap (`bundle.py:191`). Four kinds of corrupted or mismatched package were correctly rejected [V].
- **Not signed.** Checksums detect damage, not tampering. Bundles contain code that runs.

### 4.3 Contract with Product Experience Builder

Inspected read-only in `C:\dev\demo-factory-next`:

| Element | Current state |
|---|---|
| Installed at | `knowledge/bases/informatica-kb/`, 197 MB including its Python environment. `rag verify` passes [V] |
| Delivery | Package placed in `workspace/inbox/knowledge/`, then `node factory/factory.js knowledge` |
| Registry | `knowledge/ecosystems.json`: folder and MCP server name per ecosystem |
| MCP | `.mcp.json` → `informatica-docs` |
| Relies on | Manifest fields, `rag apply-update` / `verify`, 3 tool names, chunk IDs, generation number |

The contract boundary is good: the builder never reads the index or handles documents. Its registry is already designed for several ecosystems, and its own SOLUTION-GUIDE §5.4 lists multi-product requirements that match this assessment.

**However, the installer is not multi-product:** `factory/cli/knowledge.js:11` always takes the *first* registered engine, and never checks which product a package is for. A MuleSoft runtime bundle would replace the Informatica one (the old one is archived) [C]. Its "installed knowledge is unchanged" message is also inaccurate if verification fails after the folder swap [C].

### 4.4 Commands today

| Task | Command |
|---|---|
| Add documents | Copy PDFs or a zip into `documents/<collection>/` |
| Sync | `uv run rag index` |
| Test quality | `uv run rag eval` (overwrites `eval/report.md`) |
| Export a content update | `uv run rag export --index-only --archive` |
| Export a full bundle | `uv run rag export --archive` (refuses if `dist/informatica-kb` exists, **as it does now**) |
| Install in the builder | Copy to `workspace/inbox/knowledge/`, then `node factory/factory.js knowledge` |
| Verify or roll back | `uv run --frozen --directory knowledge/bases/informatica-kb rag verify` or `rag rollback` |

On Windows, close **all** Claude Code sessions using that knowledge base before installing.

### 4.5 Defects found

| # | Finding | Evidence |
|---|---|---|
| P-1 | **A package for another product is accepted.** A foreign index with the same generation replaced the Informatica index (57 documents became 1), with no warning. Nothing in the package names its product | [V] `bundle.py:191-216` |
| P-2 | **Updating fails on Windows while a session is open.** "Running servers reload automatically" is untrue there: the server holds the file open | [V] `bundle.py:235`, `search.py:96` |
| P-3 | **A failed update destroys the rollback copy.** The previous backup is replaced before the swap is attempted | [C] `bundle.py:227-237` |
| P-4 | Rollback on Windows with a session open would show a raw error | [C] `bundle.py:260`, `cli.py:190` |

---

## 5. Engineering quality

### 5.1 Critical: text encoding on Windows

`mcp_server.py:142-160` writes through standard output without setting UTF-8. On Windows this means:

| Effect | Scale [V] |
|---|---|
| Special characters (bullets, quotes, dashes) reach the assistant as `�` | 44% of chunks contain such characters; 69 of 79 test searches affected |
| **The server process crashes** on characters outside the Windows code page (file-tree lines, Japanese text) | 35 chunks; **2 of 79 test searches** |

I saw the corruption in this session's live `informatica-docs` server. With `PYTHONUTF8=1` set, the same calls all succeeded. `rag read` with piped output fails the same way. MuleSoft and Tableau content would probably trigger it more often.

### 5.2 Overall assessment

| Area | Assessment |
|---|---|
| **Code clarity** | Good. Small, readable modules; comments explain why; few dependencies |
| **Version control** | **None.** The README assumes Git ("git clone", index "committed"), but there is no repository. The engine code is also in the builder's Git as an installed copy |
| **Extensibility** | Weak. No interface for sources; PDF parsing is called directly |
| **Configuration** | Weak. Global constants and environment variables; one KB per process |
| **Duplication** | Vector size 384 hardcoded in four files; model checksum code in two places; the engine ships inside every bundle |
| **Error handling** | Uneven. Excellent for packages, poor for sync (I-1, I-5) |
| **Documentation** | Good but partly outdated (5.4) |

### 5.3 Testing

| Script | Windows result [V] |
|---|---|
| `test_incremental.py` | All checks pass, then crashes during cleanup (exit code 1) |
| `test_bundle.py` | 13 pass, 4 fail, then crashes before the last checks. The failures stem from P-2 |

Line coverage from `test_incremental.py` is **44%**. `bundle.py`, `cli.py`, `mcp_server.py` and `evaluate.py` show 0% because the other script exercises them only through separate processes, which are not measured. There are no unit tests, no test framework and no CI. Both scripts need the 262 MB of source PDFs and reference specific filenames.

### 5.4 PoC leftovers and outdated documentation

- `.DS_Store` files; `dist/` holding two copies of the bundle (101 MB).
- README: folder `local-rag-poc`, "4 packages", Mac-only figures.
- `docs/INTEGRATION.md`: "INFA Demo Factory", path `tools/informatica-kb` (now `knowledge/bases/informatica-kb`), "Tested on macOS only".

---

## 6. Multi-product readiness

### 6.1 Readiness by layer

| Layer | Readiness | Gap |
|---|---|---|
| Storage, embeddings, search | **High** | Add product, version and URL metadata |
| Integrity and compatibility checks | **High** | Add package identity |
| CLI | Medium | No way to select a knowledge base |
| MCP | Medium | Name and descriptions fixed; one KB per server |
| Packaging | Low | Names fixed; engine repeated in every bundle |
| Builder installer | Low | Handles one engine only |
| Ingestion | **Low** | PDF only |
| Evaluation | Low | One question set, tied to PDF pages |

Today's only route to a second product is a full copy of the project with edited names. For four products, that means four copies of the engine and model, about 200 MB each, plus four servers and twelve tools in every session.

**Hardcoded Informatica references:** `bundle.py:22,80`, `mcp_server.py:17,24-37`, `cli.py:132`, `extract.py:115`, `config.py:33`, `evaluate.py:73`, `pyproject.toml`, and both test scripts.

### 6.2 Can it ingest Markdown documentation today?

**No [V].** A folder containing only Markdown fails with "No PDFs found".

| Reusable as is | Needs adapting | Needs building |
|---|---|---|
| Embedding, storage, search, integrity checks | Chunk packing, sync logic, citations, schema | Downloader, llms.txt reader, Markdown parser, source tracking |

### 6.3 MuleSoft: what the site provides [V]

| Item | Finding |
|---|---|
| `llms.txt` | 45 KB, links to **234 product indexes** |
| Product `llms.txt` | Lists pages. Latest version only |
| Product `llms-full.txt` | Present for all 15 products sampled; 47 KB to 1.6 MB. There is no site-wide one |
| Page structure | Markdown headings, code blocks, **HTML tables** (19–82% of the text in four files examined), relative links and images |
| Page boundaries | Every page begins with a heading and a standard line; page counts matched the index in all four files |
| **Provenance gap** | `llms-full.txt` **does not include page URLs**. They must be matched by order or title; DataWeave has 13 repeated titles and 4 that differ from its index |
| **Change detection gap** | File dates and tags reflect each site build, not content changes; `sitemap.xml` dates looked the same in the sample. Content must be hashed |
| **Access rule** | `robots.txt` **disallows `*.md`**, although `llms.txt` links to those pages. `llms-full.txt` is allowed. `Content-Signal: ai-input=yes, ai-train=no, search=yes` |

Before noticing that rule I retrieved one `.md` page from this site, and none after.

One of our fetch tools received "404" for these addresses while direct requests succeeded, so an ingestion client needs its own reliable downloader.

### 6.4 Better option: docs.salesforce.com [V]

Salesforce publishes a unified documentation portal "designed for agents, LLMs, and direct HTTP retrieval". It covers the three new products:

| Collection | Pages listed (English) | Notes |
|---|---|---|
| MuleSoft | 12,413 | 2,758 in "latest" folders, 7,229 in versioned folders, the rest unversioned |
| Tableau | 4,050 | Desktop, Server, Cloud, Prep, APIs |
| Salesforce Developer | 42,481 | Data Cloud / Data 360 section: 4,409 |
| Salesforce Admin | 66,189 | About 3,250 entries mention Data 360 / Data Cloud (rough text match) |

| Need | docs.mulesoft.com | docs.salesforce.com |
|---|---|---|
| Machine-readable page list | Nested `llms.txt` | `manifest.jsonl` with stable ID, title and URLs |
| Source URL per page | Not in `llms-full.txt` | `portal_url` and `canonical_url` |
| Change detection | Hash the content ourselves | `content_hash` per page; on the page tested the ETag was the file's MD5, and an unchanged request returned 304 |
| Version and language | Partial | `version`, `locale`; MuleSoft page also had `release`, `latest` |
| `.md` pages allowed by `robots.txt` | No | Yes |

Cautions: the manifest does not itself contain the content hash, so an update check still needs a request per page; versions must be filtered or old releases will pollute results; stability of this portal is unknown.

**Informatica:** `docs.informatica.com/llms.txt` returned 403. PDFs remain the route.

### 6.5 Effort by capability [P]

| Capability | Size |
|---|---|
| Package identity (product, KB ID) and UTF-8 fix | Small |
| Markdown parser with heading, table and code awareness | Medium |
| llms.txt / manifest discovery and download with caching | Medium |
| Source metadata and URL citations (schema v2) | Medium; forces a new bundle |
| Engine separated from knowledge bases | Medium to large; affects the builder |
| Multi-KB evaluation | Medium, mostly writing good questions |

---

## 7. Baseline

| Measure | Value |
|---|---|
| Source files / unique documents | 64 / 57 (262 MB) |
| Pages / chunks | 7,824 / 9,474 |
| Average chunk | 1,427 characters, 353 model tokens |
| Index | 32.6 MB, generation 2, schema 1 |
| Model | bge-small-en-v1.5 int8, 384 dimensions, 34 MB, fingerprint `6c9c6101a956d62d` |
| Engine | 0.2.0 |
| Engine load / model warm-up | 0.36 s / 0.2–1.1 s |
| Builder's installed index | Same data as this project (all table rows identical) |

| Collection | Documents | Pages | Chunks | Test questions |
|---|---|---|---|---|
| Integration Cloud | 22 | 2,569 | 3,319 | 30 |
| Cloud Common Services | 11 | 1,942 | 2,409 | 17 |
| Master Data Management | 5 | 1,594 | 1,844 | 6 |
| Data Governance and Catalog | 11 | 883 | 1,003 | 15 |
| Data Marketplace | 8 | 836 | 899 | 11 |

**Reproducibility [V]:** a full rebuild on Windows produced identical text, sections and pages for all 9,474 chunks. Top-5 accuracy was the same (92%), with MRR 0.748 against 0.772. **Chunk IDs were not reproduced:** 2,528 of 9,474 (27%) differ from the current index.

---

## 8. What is worth preserving

1. **The retrieval core:** hybrid search, local model, one-file SQLite index. Fast, free to run, accurate enough to build on.
2. **The producer/consumer boundary:** the builder consumes packages and never handles documents.
3. **Package safety:** manifest, checksums, compatibility checks, staged validation.
4. **Content-hash sync**, with duplicate detection.
5. **The benchmark habit:** a measured baseline makes every later change testable.
6. **The compact MCP design:** three tools, cited results, limited output.

## 9. What needs refactoring

| Priority | Item |
|---|---|
| **Now** | UTF-8 in the MCP server and CLI (5.1) · put the project under Git · package identity (P-1) |
| **Before a second product** | Source connector interface · crash-safe sync: continue past bad files, build new index beside the old one (I-1 to I-3) · Windows-safe update and rollback (P-2, P-3) · configuration per knowledge base · stable chunk references (R-4) |
| **Alongside** | Tests in a standard framework with small sample files, running on Windows · documentation refresh · remove leftovers |

## 10. What is missing

- Product, version, language, source URL and retrieval date as stored metadata.
- Markdown and web ingestion, with caching and change detection.
- A "nothing relevant found" signal.
- Routing between several knowledge bases.
- Evaluation per product, including out-of-scope questions.
- Release process: automated tests, package signing, a content changelog.

---

## 11. Decisions and questions

### 11.1 Architectural risks

| Risk | Why it matters |
|---|---|
| **Cross-product confusion** | Search always returns something; the wrong product's answer looks credible. Wrong claims could reach customer demos |
| **Old versions mixed in** | 58% of the MuleSoft pages listed sit in versioned folders |
| **Broken source references** | Every re-index can invalidate the 206 chunk IDs the builder stores |
| **Content volume** | All four Salesforce-portal collections total about 125,000 pages, against 7,824 today. Scope must be chosen deliberately |
| **Redistribution rights** | Packages contain the full text of vendor documentation. I found no record of permission for any vendor |
| **External source changes** | Portals can change format or access rules without notice |

### 11.2 Decisions, with my recommendation [P]

| # | Decision | Recommendation |
|---|---|---|
| D-1 | One combined index or one per product? | **One per product**: independent updates, no cross-product noise. It also matches the builder's roadmap |
| D-2 | Engine inside every package, or separate? | **Separate**: one engine and model, many small knowledge packages |
| D-3 | One MCP server per product, or one for all? | **One server** with a required product choice: fewer tools, one process. This changes the contract with the builder |
| D-4 | Source for MuleSoft, Tableau, Data 360? | **docs.salesforce.com**, tested on one small product first |
| D-5 | Copy pages locally, or read them live? | **Local copy**: keeps offline use, reproducibility and provenance |
| D-6 | Keep the current embedding model? | **Keep for now**; change only if a per-product benchmark shows a need. A change forces every index to be rebuilt |
| D-7 | Stabilize first? | **Yes**: a short phase for the "Now" items |

### 11.3 Questions for you

1. **Rights:** are we permitted to package and redistribute vendor documentation, and who receives the packages (only you, colleagues, customers)?
2. **Scope:** for each product, which areas do your demos and guides need? For example, MuleSoft core platform or all 234 products?
3. **Versions:** latest release only, or must some demos match older ones?
4. **Languages:** is English enough, or do you need Arabic search?
5. **Cross-product questions:** should one question search several products, such as MuleSoft with Data 360?
6. **Platforms:** Windows only, or Mac as well?
7. **Freshness:** update on request, or on a schedule?
8. **Builder changes:** may we change Product Experience Builder's installer and MCP setup, or must the current contract stay as it is?
9. **First new product:** I suggest MuleSoft. Do you agree?

---

## Appendix: how this was verified

- Read all source, scripts, configuration and documentation; inspected the builder's integration files read-only.
- Ran `rag stats`, `rag verify`, the benchmark, both test scripts, and a full rebuild to a scratch file.
- Reproduced on scratch copies: encoding failure, corrupt PDF and zip, guard bypass, foreign package, locked update, out-of-scope and Arabic queries.
- Read public documentation endpoints directly: index files for all sources, 15 MuleSoft products sampled, and individual pages from the Salesforce portal.

Not verified: macOS behavior, network-blocked operation, rollback on Windows, installing a second product in the builder, and Salesforce or Tableau page quality beyond single samples.
