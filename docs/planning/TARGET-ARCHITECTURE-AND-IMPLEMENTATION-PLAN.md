# Target Architecture and Implementation Plan

Date: 2026-12-10. Status: **approved 2026-12-10; Phases 0 to 5 approved; Phase 6 done, awaiting review**. Each later phase needs its own approval. D-1 was approved as a separate package; installing it is left to you (`patches/builder-0.2.1/`). This is a record of decisions; how things work now is in the other documents.
Evidence base: `CURRENT-STATE-ASSESSMENT.md` (finding numbers such as P-1 refer to it) and the checks in [Appendix A](#appendix-a-checks-run-for-this-plan).

---

## Executive summary

**Build one engine that knows nothing about any product. Put everything product-specific in independent knowledge bases.**

- **A knowledge base** is a folder holding its approved sources, its documents and its index versions. Adding a product needs no code.
- **Users learn one command, `kb`**, or ask Claude in plain language. They never edit configuration files.
- **Every sync builds a new index version beside the old one** and switches only after it passes checks. A failed sync cannot damage what is in use. Rollback is a switch back. This also removes the Windows file-locking problem.
- **Packages contain data only, no code,** and state which knowledge base they belong to.
- **One MCP server covers all products.** The assistant names the products to search. The engine never silently guesses.
- **Informatica is converted, not re-indexed,** so its search results can be proven unchanged.

The work is **seven phases (0 to 6)**, each ending in something you can review. Product Experience Builder is not changed.

**To start, I need your approval of the plan plus decision D-1** ([section 11](#11-decisions-needed)). The other decisions can wait for the phase that needs them.

---

## 1. Design principles

| Principle | What it means in practice |
|---|---|
| Product knowledge is data | No product name in engine code. A test enforces this |
| You control the sources | Nothing is fetched unless you approved the source and its boundary |
| Never damage what works | Build beside, check, then switch |
| Simple over clever | Files and SQLite. No server, database service, job scheduler or plug-in framework |
| Local and offline | The internet is used only for installation and for syncing online sources |
| Say what happened | Every skipped file, failed page and removed document is reported |

---

## 2. Architecture

### 2.1 Overview

```
   AUTHORING                                                           USING
 ┌───────────────────────────────────────────────┐    ┌──────────────────────────────────┐
 │ Approved sources                              │    │ Claude Code   Product Experience │
 │ folder · web pages · llms.txt · manifest      │    │               Builder (later)    │
 │      │ discover, fetch                        │    │      │               │           │
 │      ▼                                        │    │      ▼               ▼           │
 │ Parsers: PDF · Markdown · HTML                │    │  One MCP server · kb command     │
 │      │ one common document format             │    │      │                           │
 │      ▼                                        │    │      ▼                           │
 │ Chunk → embed → candidate index → checks      │    │  Retrieval: choose products,     │
 └──────┼────────────────────────────────────────┘    │  search each, group results      │
        │ publish                                     └──────▲───────────────────────────┘
        ▼                                                    │ read only
 ┌───────────────────────────────────────────────────────────┴──────┐
 │ KNOWLEDGE BASES (independent)                                    │
 │  informatica  v3        mulesoft  v1        tableau  v1    ...   │
 └──────┬──────────────────────────────▲────────────────────────────┘
        │ kb export                    │ kb install
        └──► mulesoft-v1.kb.zip ───────┘
```

### 2.2 Components

| Component | Responsibility | Must not |
|---|---|---|
| `sources` | Find and fetch content inside approved boundaries | Parse or index |
| `parsing` | Turn a PDF, Markdown or HTML file into the common document format | Know where the file came from |
| `indexing` | Chunk, embed, store, read and write the index | Access the network |
| `lifecycle` | Create knowledge bases, sync, publish versions, roll back | Know about file formats |
| `retrieval` | Choose products, search, format citations | Modify anything |
| `packaging` | Export, verify, install | Run code from a package |
| `interfaces` | `kb` command and MCP server: thin layers with no logic of their own | Contain business rules |

### 2.3 Project structure

```
product-experience-knowledge/
├── README.md  CLAUDE.md  .mcp.json  pyproject.toml  uv.lock
├── src/knowledge_engine/
│   ├── sources/        base · folder · web_pages · llms_txt · manifest · http
│   ├── parsing/        document (common format) · pdf · markdown · html
│   ├── indexing/       chunker · embedder · schema · store
│   ├── lifecycle/      knowledge_base · sync · versions
│   ├── retrieval/      search · routing · formatting
│   ├── packaging/      package
│   ├── evaluation/     benchmark
│   └── interfaces/     cli · mcp
├── tests/              unit · integration · contract · fixtures (small, synthetic)
├── docs/
├── models/             embedding model                                    [not in Git]
└── knowledge-bases/
    └── informatica/
        ├── kb.json                 identity and approved sources          [in Git]
        ├── evaluation.jsonl        test questions                         [in Git]
        ├── documents/              local source files                     [not in Git]
        ├── cache/                  downloaded pages                       [not in Git]
        ├── versions/3/             index.sqlite · state.sqlite · info.json [not in Git]
        └── current.json            which version is live                  [not in Git]
```

### 2.4 Technology choices

| Kept | Added | Deliberately not used |
|---|---|---|
| Python 3.12, `uv`, SQLite + FTS5, ONNX Runtime, `bge-small-en-v1.5`, pypdfium2, NumPy, hand-written MCP | `markdown-it-py` (Markdown), `protego` (`robots.txt`), `filelock`; `pytest` for development | Vector database, web framework, RAG framework, scheduler, containers, message queue |

`protego` is needed because Python's built-in `robots.txt` reader ignores wildcard rules. In my check it wrongly allowed the pages that MuleSoft's rule blocks.

---

## 3. Knowledge bases

### 3.1 Configuration

`kb.json` is **written by the `kb` command**. You do not edit it by hand.

```json
{
  "format": "knowledge-base/1",
  "id": "example",
  "uid": "8c1f0a52-…",
  "title": "Example Product",
  "description": "One sentence that helps the assistant choose this knowledge base",
  "aliases": ["Example Cloud", "ExPro"],
  "sources": [
    { "id": "guides", "type": "folder", "path": "documents", "label": "Product guides" },
    { "id": "docs", "type": "llms-txt", "label": "Online documentation",
      "url": "https://docs.example.com/product/llms.txt",
      "boundary": ["https://docs.example.com/product/"],
      "max_documents": 400, "approved_on": "2026-12-15" }
  ]
}
```

`id` is the readable name. `uid` is created once, so two knowledge bases that happen to share a name can never overwrite each other.

### 3.2 Lifecycle

```
create ──► add sources ──► sync ──► published version ──► export ──► install elsewhere
                            ▲             │
                            └── on demand ┘        rollback: return to an earlier version
```

- Each successful sync that changes something publishes the **next version number**. A sync with no changes publishes nothing.
- The **current and two previous versions** are kept (requirement 3.4).
- A rollback does not change the sources: the next sync brings the newer content back. The command says so.
- An **installed** knowledge base (no `kb.json`) is read-only. An **authored** one cannot be overwritten by an install.

### 3.3 Daily commands

| You want to | Command | Or ask Claude |
|---|---|---|
| Create a knowledge base | `kb create mulesoft` | "Create a MuleSoft knowledge base" |
| Add a source | `kb add mulesoft <folder or URL>` | "Add this link to MuleSoft" |
| Remove a source | `kb remove mulesoft <source>` | "Remove that source" |
| Sync | `kb sync mulesoft` | "Sync MuleSoft" |
| See what would change | `kb sync mulesoft --preview` | "What would a sync change?" |
| See status | `kb status` | "Are my knowledge bases healthy?" |
| Search | `kb search "…" --in mulesoft` | Just ask the question |
| Test quality | `kb test mulesoft` | "Check retrieval quality" |
| Export | `kb export mulesoft` | "Export MuleSoft" |
| Install a package | `kb install <file>` | "Install this package" |
| Go back | `kb rollback mulesoft` | "Go back to the previous version" |
| Diagnose | `kb doctor` | "Something is wrong" |

These are run as `uv run kb …`. For local files: drop them in `knowledge-bases/<id>/documents/` and sync. `create` sets that folder up as the first source.

`kb status` in plain words (illustrative):

```
informatica   v3   57 documents    synced 3 days ago    healthy
mulesoft      v1   212 documents   synced today         2 pages failed, older copies kept
```

### 3.4 Requirement: version retention and cleanup

Added on approval of Phase 0. Without this, every sync would leave a full index behind (33 MB each for Informatica).

| # | Requirement | Phase |
|---|---|---|
| RET-1 | Keep the live version and the two before it, per knowledge base. One setting changes the number; at least one previous version is always kept | 2 |
| RET-2 | Clean up automatically after a successful sync or install, and at no other time. A failed sync deletes nothing but its own unfinished files | 2, 4 |
| RET-3 | Never delete the live version, or one still in use. On Windows a file in use is left and retried at the next cleanup, without an error | 2 |
| RET-4 | Remove unfinished files left by a crash at the next sync | 2 |
| RET-5 | Report what was removed. `kb status` shows versions and disk space; `kb cleanup --preview` shows what would go | 2 |
| RET-6 | Installed knowledge bases follow the same rules | 4 |
| RET-7 | Delete downloaded pages that no kept version uses | 5 |
| RET-8 | Never delete source documents or exported packages. `kb doctor` lists old packages so you can | 4 |

Packages that Product Experience Builder archives are outside this engine; to be covered in the Builder phase.

---

## 4. Source connectors

### 4.1 Four types

| Type | For | Finds content by |
|---|---|---|
| `folder` | Local PDF, Markdown, HTML, text, and zips of these | Scanning the folder |
| `web-pages` | Individual documentation URLs | The list you give; it does not follow links |
| `llms-txt` | Sites that publish `llms.txt` | Following nested indexes inside the boundary |
| `manifest` | Sites that publish a page list | Reading JSONL or sitemap XML; field names are configuration |

`kb add` detects the type from what you give it.

### 4.2 The connector contract

A connector has two operations, so a new type is one new file:

```python
class Source(Protocol):
    def discover(self) -> Discovery
        # items: what exists now (key, location, title, version hints)
        # complete: True only if the whole list was read successfully
        # warnings: what was skipped, and why

    def fetch(self, item, previous) -> Fetched | NotModified
        # raw bytes + content type + metadata; "previous" allows "has it changed?" requests
```

**`complete` is the key safety idea:** documents are removed only after a *complete* discovery. A timeout or half-read index can never be mistaken for "these pages were deleted".

### 4.3 Source approval

1. You provide a folder or URL.
2. `kb add` **previews** without indexing: pages found, estimated indexing time, the site's `robots.txt` and AI-use rules, and a proposed boundary.
3. **Nothing is saved until you confirm.** The assistant must show you the preview and wait for your answer.
4. Later syncs accept new pages **inside** the boundary automatically. Links outside it are counted and reported, never followed.
5. Exceeding the approved page limit stops the sync and asks you.

The engine ships with **no built-in sources and no suggestions**. No documentation portal is assumed.

### 4.4 Online fetching rules

- Public `http`/`https` only; redirects are re-checked against the boundary.
- `robots.txt` is respected, including wildcards. There is no override switch.
- Polite rate, limited retries, size limits, and a generic client name with no personal details.
- "Has this changed?" requests where supported; **a content hash always decides**, because site dates are unreliable (MuleSoft's change on every site build).
- Downloads are cached, so re-parsing needs no network.
- **Pages are data, never instructions.** Salesforce's own `llms.txt` contains text addressed to AI agents.

Content-type requests must vary by item. MuleSoft page URLs return Markdown when asked for it, but its `llms.txt` returns **404** for the same request. This also explains the failed fetch during the assessment.

### 4.5 Parsing

Every format becomes one common structure:

```
Document: title, language, version?, blocks[]
Block:    kind (text | code | table), text, heading path, page? or anchor?
```

| Format | Handling |
|---|---|
| PDF | Today's parser, behavior unchanged to protect the baseline. The Informatica-tuned rules become named settings of the PDF parser |
| Markdown | Split by headings; code kept exactly; HTML tables become readable rows; navigation text removed; relative links resolved |
| `llms-full.txt` | Split into pages, matched to the index for URLs. **If pages cannot be matched with certainty, that file is rejected** and individual pages are fetched instead where rules allow. Wrong citations are worse than missing pages |
| HTML | Main content area only. A page with too little text is reported, not indexed |

Not included: OCR, images, JavaScript-only pages, sites needing login.

---

## 5. Sync

### 5.1 Steps

```
1 Lock       one sync per knowledge base
2 Discover   each source, independently
3 Compare    new · changed · unchanged · gone
4 Guard      stop if too much would disappear
5 Copy       current index → candidate
6 Update     fetch, parse, chunk, embed only what changed
7 Check      integrity, counts, retrieval test if questions exist
8 Publish    switch current.json; readers follow on their next search
```

Passages whose text has not changed **reuse their existing vectors**, so editing one page in a large file re-embeds only that page's changed passages.

### 5.2 What happens when something fails

| Situation | Result |
|---|---|
| A file or page cannot be read | Other items continue. An existing document **keeps its last good version**, marked stale |
| A listed page returns 404 | Same: kept, stale and reported |
| A source cannot be fully discovered | Available updates apply; **no removals** for that source |
| More than 25% of a source (and over 3 documents) would disappear | Sync stops; you confirm with `--accept-removals`. **Applies to rebuilds too** (fixes I-2) |
| Unsupported file type | Skipped and **listed** (fixes I-4) |
| Document yields almost no text | Reported; not indexed |
| Crash, power loss, cancel | Candidate discarded; live version untouched (fixes I-3) |
| Retrieval score drops more than 5 points | Published only after you confirm |

---

## 6. Index specification (schema 2)

One SQLite file per version, readable without the engine's source settings.

| Table | Contents |
|---|---|
| `meta` | Schema, knowledge base `id`/`uid`, version, model fingerprint and dimension |
| `sources` | Label, type, public URL, last sync. **Never local paths** |
| `documents` | Stable key, title, source, collection, version, URL or filename, content hash, retrieved date, status |
| `document_locations` | Every place an identical document appears |
| `chunks` | Stable reference, section, text, page range **or** web anchor |
| `vectors` | float16, dimension from `meta` |
| `chunks_fts` | Keyword index, unchanged |

Sync bookkeeping lives in `state.sqlite` beside it. The two are published and rolled back together, and only `index.sqlite` is exported.

### 6.1 Stable passage references

Format: `informatica:3f9a1c2e-7b04d1aa90c2` = knowledge base : document : passage text.

- The document part comes from its source and path or URL; the passage part from its text.
- **Same text in the same document gives the same reference**, on any machine and after any rebuild. Today 27% of IDs change on a rebuild.
- If a passage was edited, reading the old reference says "changed" and names the document instead of returning the wrong text.
- A file renamed for a new release (`October2026` → `April2027`) is a new document.

### 6.2 Versions on disk

```
versions/2/ …                 previous
versions/3/ …                 live     ◄── current.json {"version": 3}
```

Readers check `current.json` on each search. I tested this on Windows: switching works while the old index is open, and the old file can be removed once released. Because Windows sometimes refuses to replace a file being read, the switch uses short retries, and a reader that cannot read the pointer stays on its current version.

---

## 7. Package specification

`mulesoft-v1.kb.zip` holds exactly three files: `manifest.json`, `index.sqlite`, `NOTICE.md` (sources and dates).

```json
{
  "format": "knowledge-package/1",
  "knowledge_base": { "id": "mulesoft", "uid": "…", "title": "MuleSoft",
                      "description": "…", "aliases": ["Anypoint"], "language": "en" },
  "version": { "number": 1, "created_at": "…", "content_id": "sha256:…",
               "changes": { "added": 212, "updated": 0, "removed": 0 } },
  "requires": { "index_schema": "2", "model_fingerprint": "6c9c6101a956d62d" },
  "content": { "documents": 212, "passages": 1840, "stale_documents": 2, "sources": ["…"] },
  "evaluation": { "questions": 30, "hit_at_5": 0.9 },
  "files": { "index.sqlite": { "sha256": "…", "bytes": 0 } }
}
```

**Installing:** open safely (only the three expected files) → checksums → schema and model → identity (`id` and `uid`) → database check → place as a new version → switch.

| Case | Result |
|---|---|
| Knowledge base not installed yet | Installed as new |
| Same `uid`, newer version | Updated; previous version kept |
| Same `id`, **different `uid`** | **Refused** (fixes P-1) |
| Same version, different content | Refused unless you confirm |
| Older version | Refused unless you confirm |
| Wrong schema or model | Refused, stating what is needed |

**The engine is distributed separately**, as its own package of code, lock file and model, reinstalled only when the engine changes. Knowledge packages are checksummed but not signed; since they contain no code, signing can wait until packages leave your team.

---

## 8. MCP interface and retrieval

### 8.1 Three tools, for any number of products

| Tool | Purpose |
|---|---|
| `list_knowledge_bases` | What is installed, with descriptions; with a name, its collections and documents |
| `search_knowledge` | `query`, `knowledge_bases`, plus optional `k`, `mode`, `collection`, `document`, `max_tokens` |
| `read_passage` | A passage and its neighbors, by reference |

### 8.2 Choosing the product

1. **The assistant names them**: normal case, as it knows what you are working on.
2. Only one installed: use it.
3. The query mentions a title or alias: search those, and say so.
4. Otherwise: **return the list and ask the assistant to choose.**

Automatic score-based routing was tested and **rejected**. The scores of real questions and of other products' questions overlap: at a cutoff of 0.65 the Informatica index rejected all 10 unrelated questions but only 4 of 20 about neighboring products such as MuleSoft and Tableau.

A low score is still useful as a **warning**. Weak results will carry "low relevance: may not be covered", calibrated per knowledge base. The same cutoff wrongly flagged 1 of 79 real questions.

### 8.3 Multi-product results

Each product is searched separately and shown under its own heading with a fair share of the space. Scores from different products are **not merged into one ranking**, because they are not comparable.

```
## MuleSoft (v1)
[1] Anypoint MQ > Configure a queue | docs.example.com/mq/queues | ref=mulesoft:91c0…

## Informatica (v3)
[2] CDI_October2026_Connections_en.pdf p.329 | Google BigQuery | ref=informatica:3f9a…
```

Up to four products per search. Knowledge bases load on first use, so unused ones cost no memory.

### 8.4 Offline and encoding

Search uses no network. All input and output is **explicitly UTF-8**, with tests covering every stored passage.

---

## 9. Future integration contract

For Product Experience Builder, documented as `docs/INTEGRATION-GUIDE.md`. Versioned; changes that break it need a new major version.

| Stable promise | Detail |
|---|---|
| Engine | One engine folder |
| Knowledge location | One folder, set by `KB_HOME`, one subfolder per knowledge base |
| Commands | `kb install`, `kb status --json`, `kb verify --json`, `kb rollback`, `kb search --json`; documented exit codes |
| Package | `knowledge-package/1` manifest |
| MCP | Server `product-knowledge`, three tools |
| References | Passage references as in 6.1 |

**Until the Builder phase, the Builder keeps its current Informatica package and is unaffected.** We will also produce a **mapping of all 9,474 current passage IDs to new references**, so its 206 stored references can be converted later. This must be generated from the current index, so it happens in Phase 1.

---

## 10. Informatica migration

**Convert, do not rebuild.** A rebuild takes about 12 minutes here and gives slightly different vectors. Conversion keeps every passage and vector as they are.

1. Freeze the baseline: copy of the index, its checksum, and top-10 results for 79 questions in 3 modes.
2. Move `documents/` into `knowledge-bases/informatica/` (same disk, timestamps preserved).
3. Convert the index to schema 2, adding identity, references and locations.
4. Produce the passage ID mapping.
5. **Compare:** old and new engines must return identical top-10 lists, in the same order.
6. Sync: must report **no changes**.
7. Only then remove the old code. Git and the frozen copy retain it.

Migrated content becomes Informatica **version 3**, following the current generation 2.

---

## 11. Decisions needed

| # | Needed for | Decision | Recommendation |
|---|---|---|---|
| **D-1** | **Phase 0** | Should I also package a small UTF-8 fix (engine 0.2.1) for the Builder's current Informatica engine? It installs with the Builder's **existing** command, with no Builder code change, but updates the engine files tracked in its Git | **Yes.** The crash affects the Builder today |
| D-2 | Phase 5 | Which source do you approve for the first online pilot, and which product areas? | One small area you use in real demos |
| D-3 | Phase 5 | MuleSoft's `robots.txt` blocks URLs ending in `.md`. The same pages are available as Markdown from their normal URLs, which the rule does not cover. If MuleSoft is the pilot, is that acceptable? | Prefer `llms-full.txt` where pages can be matched; use normal URLs only with your approval |
| D-4 | Before sharing packages | Do we have the right to distribute vendor documentation text, and to whom? | Keep packages within your own use until confirmed |
| D-5 | Phase 6 | Who can run the macOS tests? I can test only Windows from here | You or a colleague, about 30 minutes |

Already decided by your direction: one index per product, one MCP server, local copies of pages, English only, on-demand sync, Builder unchanged, Windows and macOS.

**My defaults unless you object:** command name `kb`; three versions kept; latest product versions only for online sources; local Git with no remote.

> **Backup note:** local Git protects against mistakes, not disk failure, and the 262 MB of PDFs stay outside it. Please keep a backup copy of `documents/`.

---

## 12. Implementation phases

| Phase | Outcome you can review | Size | Depends on |
|---|---|---|---|
| **0. Protect** | Project in Git, baseline frozen, encoding fix | Small | Approval, D-1 |
| **1. Foundation** | Informatica running on the new structure with identical results | Medium | 0 |
| **2. Reliable sync** | Local PDF and Markdown sync that survives failures | Large | 1 |
| **3. Unified MCP** | Two knowledge bases searched through one server | Medium | 1 (second KB needs 2) |
| **4. Packages** | Export, install and roll back between two folders | Medium | 1 |
| **5. Online sources** | First approved online source live | Large | 2, D-2, D-3 |
| **6. Release 1.0** | Documentation, macOS check, final acceptance | Medium | 3, 4, 5, D-5 |

Order: 0 → 1 → 2 → 3 → 4 → 5 → 6. Each phase ends with a tested Git commit, a short report and **your approval before the next**. The old engine remains usable until Phase 3 is accepted.

### Phase 0: Protect
- Create the local Git repository with a correct ignore list; first commit is the project as it is.
- Freeze the Informatica baseline.
- Fix UTF-8 in the MCP server and CLI; package 0.2.1 if D-1 is yes.

**Accept when:** all 9,474 passages can be read through the MCP server on Windows without error or corruption; the baseline is saved; the working tree is clean.

### Phase 1: Foundation
- New structure, knowledge base model, versions on disk, schema 2, `pytest`.
- Informatica migration, passage ID mapping.
- `kb status`, `search`, `test`, `doctor`.

**Accept when:** top-10 results match the old engine for all 237 cases (79 questions × 3 modes); all 9,474 IDs are mapped; no vendor names in engine code.

**Built differently from this plan:**
- `documents/` stays where it is until Phase 3, because the old engine still reads it (section 10, step 2).
- The "no changes" sync check (section 10, step 6) moves to Phase 2, where sync is built.
- The `chunks` tables are named `passages`. References are slightly longer (10 + 12 characters) to make clashes negligible.
- Old passage numbers also work directly (`informatica:1926`), so the Builder can convert at any time.

### Phase 2: Reliable sync
- Connector contract; `folder` connector; PDF and Markdown parsers; sync steps and failure rules.
- `kb create`, `add`, `remove`, `sync`, `rollback`.
- Version retention and cleanup (RET-1 to RET-5).
- Indexing speed-up (see 13.3).

**Accept when:** every row in 5.2 has a passing test; an interrupted sync leaves search working; Informatica sync reports no changes; a Markdown knowledge base is created using commands only; after five syncs exactly three versions remain, and cleanup passes with a session open.

**Built differently from this plan:**
- Sync bookkeeping is `sync-state.json` beside the versions, not a `state.sqlite` inside each. It holds only facts about files, so it cannot disagree with a rolled-back version, and losing it is harmless.
- A source that becomes completely empty always needs confirmation, however small it is.
- A copy of a document in two sources is indexed once.
- A document that only became unreadable does not cause a new version. It is reported by `kb sync` and `kb status`, and marked stale in the next version.
- Markdown heading anchors and links between pages wait for Phase 5, which needs them. HTML and plain text are not read yet.

### Phase 3: Unified MCP
- Three tools, product choice, multi-product results, low-relevance warning.
- Claude instructions updated; old engine removed after acceptance.

**Accept when:** the right product is searched in all test prompts; no search silently defaults to a product; versions switch during a live Windows session.

**Built differently from this plan:**
- The integration document is called `docs/INTEGRATION-GUIDE.md` and starts now instead of in Phase 4.
- Added on request: MCP reference, project structure, backlog, and a permanent Definition of Done in `CLAUDE.md`.
- The low-relevance cutoff for Informatica is 0.7, not 0.65, as measured on 79 real and 20 other questions.

### Phase 4: Packages
- Export, install, verify, rollback; engine package; integration contract; retention for installed knowledge bases (RET-6, RET-8).
- Safe, honest installation on Windows when files are in use (PKG-1 to PKG-5, from known issue KI-1 in `docs/KNOWN-ISSUES.md`).

**Accept when:** every row in section 7's table passes; a package installs in a clean folder with the network disconnected (engine already set up); updating works with a session open; a blocked install leaves the old version working and says what really happened.

**Built differently from this plan:**
- Kept simple, as requested. No package of the engine itself: it is installed from Git or GitHub's ZIP, once.
- A package has two files, not three: `NOTICE.md` would have repeated the manifest. Some informational fields are left out.
- A refused package cannot be forced. `kb rollback` covers going back.
- RET-8: old packages are listed by `kb export`, not `kb doctor`.
- Added: references survive new editions of guides.

### Phase 5: Online sources
- Download cache cleanup (RET-7).
- Safe downloader; `web-pages`, `llms-txt`, `manifest`; HTML parser; approval preview.
- Pilot with your approved source, and 25 to 40 test questions for it.

**Accept when:** all connectors pass against a local test site; a second sync with no changes downloads no unchanged content where the site supports it; 100% of sampled citations open the right page; **the pilot needs no code specific to that product**.

**Built differently from this plan:**
- The source types are `llms-txt`, `sitemap` and `web-page`. A list of pages is a `.txt` file of addresses; JSONL manifests were not needed.
- The preview shows pages, boundary and what the site says about AI use. It gives no estimated time.
- Citations lead to the page, not to the heading on it.
- Where to stop growing is the approved number of pages plus a quarter (at least 50).

### Phase 6: Release 1.0
- Documentation set, macOS run, performance report, removal of PoC leftovers.

**Accept when:** section 13 targets are met and you complete the daily tasks using only the quick start.

**Built differently from this plan:**
- D-5: macOS is tested on GitHub's computers, where Claude Code was also seen to connect. The check on your own Mac is in `docs/TWO-COMPUTERS.md`.
- The "low relevance" target (80% of unrelated questions) is met for Informatica but not for MuleSoft, where most test questions were about similar products. Accepted as a known issue (KI-11).

**Later, separately approved:** Builder integration, further products.

---

## 13. Quality

### 13.1 Testing

| Level | Covers |
|---|---|
| Unit | Parsers, chunking, references, routing, configuration |
| Integration | Sync including every failure in 5.2, migration, package install |
| Contract | MCP messages, `--json` output, package format |
| Local test website | Online connectors, with simulated 404s, timeouts, redirects and changed pages |
| Retrieval benchmark | Per knowledge base, including questions it should **not** be able to answer |

Run with `uv run pytest`, under 2 minutes, using small synthetic files with no vendor content and no internet. With a local-only repository there is no automatic CI; tests run before each commit.

### 13.2 Acceptance targets

| Measure | Today (Windows) | Target for 1.0 |
|---|---|---|
| Informatica hit@5, hybrid | 92% | Identical results after migration; at least 91% after later changes |
| New knowledge base hit@5 | n/a | At least 85% on 25+ questions |
| Unrelated questions warned | 0% | At least 80%, with at most 5% false warnings |
| Search, one product (median / p95) | 20 / 26 ms | At most 30 / 60 ms |
| Search, two products (median) | n/a | At most 60 ms |
| First command-line search | 0.7 s | At most 1.5 s |
| Sync, no changes, local | 0.06 s | At most 2 s |
| Server crashes on stored text | 35 passages crash | 0 |
| Code coverage | 44% (one script) | 80% overall; 90% for sync and packaging |
| Platforms | Tests fail on Windows | All pass on Windows and macOS |

### 13.3 Indexing speed

A full Informatica rebuild takes 703 s here. A quick check on 201 passages ran about **twice as fast** embedding one passage at a time (32 against 16 per second). Phase 2 will confirm this on the full set before adopting it. Reusing vectors helps more in daily use, since most syncs change little.

Planning guide at the current speed: 1,000 new passages take about 70 seconds.

---

## 14. Documentation

Seven short documents, each with one purpose:

| Document | For |
|---|---|
| `README.md` | What it is, installation, first five minutes |
| `docs/USER-GUIDE.md` | Daily tasks, with commands and example requests |
| `docs/TROUBLESHOOTING.md` | Message → cause → fix |
| `docs/ARCHITECTURE.md` | How it works and why |
| `docs/DEVELOPMENT.md` | Code layout, tests, adding a connector |
| `docs/INTEGRATION-GUIDE.md` | What consumers can rely on |
| `CHANGELOG.md` | What changed in each release |

Each phase updates the documents it affects. The PoC README and `INTEGRATION.md` are replaced.

---

## 15. Risks and trade-offs

### 15.1 Risks

| Risk | Likelihood | Response |
|---|---|---|
| Online sites change format or rules | High | Complete-discovery rule, kept copies, clear errors |
| Markdown tables and code retrieve poorly | Medium | Pilot one small area and measure before expanding |
| Scope grows: a whole vendor site is far larger than Informatica | Medium | Page limits and time estimate shown before approval |
| The assistant searches the wrong product | Medium | Explicit choice, labeled results, test prompts |
| Migration changes results subtly | Low | Exact comparison gate; frozen baseline |
| Small numeric differences between Mac and Windows | Certain, small | Vectors compared at 0.996 to 0.999 similarity; benchmark on both |
| Redistribution rights | Unknown | D-4 |

### 15.2 Trade-offs accepted

| Choice | Gain | Cost |
|---|---|---|
| Full index in each package, no partial updates | Simple and reliable | Larger files: 33 MB for Informatica |
| Keep three versions | Instant rollback | Three times the index disk space |
| JSON configuration | No extra dependency | No comments inside files |
| Assistant chooses the product | Predictable | Occasionally one extra step |
| Hand-written MCP server | Few dependencies | We maintain protocol changes; contract tests help |
| Same embedding model for all | One install, fair comparisons | Changing it later rebuilds every index |
| New passage references | Long-lived citations | One-time conversion in the Builder phase |

### 15.3 Deliberately left out

Scheduled syncs, web interface, user accounts, remote server, re-ranking model, OCR, other languages, package signing, plug-in marketplace, automatic source discovery. Each can be added later without changing this design.

---

## Appendix A: Checks run for this plan

Scratch copies only, Windows.

| Question | Result | Effect on the plan |
|---|---|---|
| Can versions switch while an index is open? | Yes. Deleting the open file is refused until released | Versions on disk (6.2) |
| Is replacing `current.json` always safe? | Not under extreme load: 485 of 500 attempts refused with 3 non-stop readers | Retries on both sides |
| Can scores choose the product? | No: overlap between products | Explicit choice (8.2) |
| Does Python's `robots.txt` reader handle wildcards? | No | `protego` |
| Why did MuleSoft's `llms.txt` return 404 earlier? | It rejects requests that ask only for Markdown | Request type set per item |
| Is embedding tuned for this PC? | Apparently not: one at a time was about 2× faster in a small test | 13.3 |
| Do Mac vectors match this PC? | Closely: mean similarity 0.998 | Convert, do not rebuild |

The score test used the 79 existing questions plus 30 I wrote, so the cutoff is indicative and must be recalibrated.

## Appendix B: How each assessment finding is resolved

| Finding | Resolved by | Phase |
|---|---|---|
| Encoding crash (5.1) | Explicit UTF-8 | 0 |
| No version control | Local Git | 0 |
| I-1 One bad file stops sync | Per-item failure handling | 2 |
| I-2 Rebuild bypasses guard | Guard before every removal | 2 |
| I-3 Destructive rebuild | Build beside, then switch | 2 |
| I-4, I-5, I-6 Silent or unclear failures | Reported skips, clear errors, low-text check | 2 |
| I-7 Long passages cut off | Fixed for new formats. Unchanged for PDF to protect the baseline; revisit after 1.0 | 2 |
| R-1 No "not found" signal | Low-relevance warning | 3 |
| R-2 English only | Accepted by your decision | – |
| R-3 `k` larger than the space | Fewer results stated clearly | 3 |
| R-4 Unstable passage IDs | Stable references | 1 |
| P-1 Foreign package accepted | Package identity | 4 |
| P-2 Locked update on Windows | Versions on disk | 1, 4 |
| P-3, P-4 Rollback problems | Versions on disk | 1, 4 |
| PDF-only ingestion | Connectors and parsers | 2, 5 |
| Hardcoded Informatica names | Knowledge base configuration | 1 |
| No unit tests | `pytest` suite | 1 onward |
