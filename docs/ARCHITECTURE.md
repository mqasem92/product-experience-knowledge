# Architecture

How Release 1.0 works, and why. What may come next is in the [backlog](BACKLOG.md).

## The main idea

The **engine** (`src/knowledge_engine/`) knows nothing about any product. Everything about a product is data, in its
**knowledge base** (`knowledge-bases/<id>/`). Adding a product must never need a code change. A test fails if a product
name appears in engine code.

```
knowledge-bases/informatica/
  kb.json               identity, description, sources               [Git]
  evaluation.jsonl      test questions                               [Git]
  passage-id-map.json   old passage numbers and their new references [Git]
  documents/            the documents
  current.json          which version is live
  versions/3/           index.sqlite and info.json
  downloads/            kept web pages (only with web sources)
  sync-state.json       what the last sync learned; may be deleted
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
- **Three versions are kept**: the live one and the two it came from (`keep_versions` in `kb.json`). Others, including
  versions you rolled back from, are removed after a successful sync. On Windows, a version in use is left for later.

## Sync

`syncing/sync.py` builds the next version from a copy of the live index:

| Step | What happens |
|---|---|
| 1. Discover | List every source. Files whose size and date are unchanged are not opened |
| 2. Guard | Recognize new editions of guides. Stop if too many documents would be removed |
| 3. Parse | Read only new and changed documents |
| 4. Write | Apply the differences to the copy. A passage whose text existed before reuses its vector |
| 5. Check | Database integrity, then the knowledge base's test questions |
| 6. Publish | Make it live, then remove old versions |

If nothing changed it stops after step 2 and publishes nothing.

**When in doubt, keep.** A document that cannot be read keeps its last good content. A document is removed only if its
source was listed completely.

**Interruptions.** Nothing is live before step 6, so stopping at any point is safe. Vectors, the slow part, are saved as
they are made (`.vectors.sqlite`), and the next sync reuses them.

**`sync-state.json` holds only facts about files** (this size and date means this content), never about versions. So a
rollback cannot make it wrong, and losing it only costs reading the files again.

**One change at a time.** Sync, rollback and the like take a lock per knowledge base. The system releases it if the
process dies. Searching needs no lock.

### Documentation on the web

```
kb add <url>      survey: read only the lists of pages, show them, wait for approval   -> kb.json
kb sync           survey again -> download -> one Markdown text per page -> the six steps above, as for files
```

| Part | Module | Does |
|---|---|---|
| Downloader | `sources/web.py` | Every request. Boundary, robots.txt, pauses, retries, and the kept downloads |
| Page lists | `sources/pages.py` | Types `llms-txt`, `sitemap` and `web-page`. Turns a list into pages with contents |
| `llms.txt` | `sources/llms_txt.py` | Reads the format, and splits `llms-full.txt` |
| HTML | `sources/html.py` | Web page to Markdown: the main content only |

**One file instead of hundreds.** Many sites offer a guide's pages together as `llms-full.txt`. It is used if each page
in it can be matched **with certainty** to one in the guide's `llms.txt`: the same number, the same titles, the same
order. Otherwise the pages are downloaded one by one, if robots.txt allows. A wrong citation is worse than a missing page.

**What changed** is decided twice. The site is asked (ETag, Last-Modified), so unchanged files are not sent again. Then
the content of *each page* is compared, because sites often rebuild everything at once. Only pages whose text differs
are indexed, and within them only passages that differ get a new vector.

**Duplicates.** A page has one address, however often it is listed. Pages with identical text are one document with
several locations. Passages repeated in different pages stay in each.
Lists of links under "See also" are left out: they answer nothing, but would be found.

**Provenance.** Each document has the page's public address, its collection (the guide), a content checksum and when it
was read. Passages cite the address.

**Downloads** are kept in `downloads/<source>/`, so a changed parser needs no network. Those no longer listed are deleted
after a complete sync.

**Safety.** A web page is data: nothing on it is run or obeyed. Only public http(s) addresses in the approved folder are
read, redirects included; not addresses on the local network. robots.txt is always obeyed. Requests identify
themselves as `knowledge-engine/1.0` and carry nothing about the user. A file may be at most 30 MB.

A new kind of source is one module in `sources/`; a new file format is one module in `parsing/`.

## Passage references

`informatica:1ee6eb9fbf-4d1d60583615` = knowledge base : document - passage.

- The document part comes from its source and its path or URL. The passage part comes from its text.
- The same text in the same document keeps its reference on every computer and after every rebuild.
- If the text was edited, the old reference says "has changed" and names the document. It never shows other text.
- Moving or renaming a file gives it new references, because the path is part of them. The old ones keep working.
- **A new edition of a guide** takes over the references of the old one, for passages with exactly the same text. It is
  recognized by its file name without the release date, within one source, and only if the pair is unambiguous. Not by
  its content: some different guides share up to 85% of their passages.
- A copy of a document is not indexed again, and does not change the original's references.
- **Old passage numbers still work** after the knowledge base name: `informatica:1926`. The index keeps them in
  `reference_aliases`, and `passage-id-map.json` lists them all.

## Packages

`lifecycle/packages.py`. A package is one index version and a manifest, in a ZIP file
([specification](PACKAGE-FORMAT.md)). Installing adds a version exactly as a sync does, so everything above about
versions holds for it too. A knowledge base is either **maintained** here, with sources, or **installed** here, from
packages, never both: otherwise two computers would each make their own "version 4". In a copy of the project on a second computer,
it counts as installed until it is synced there.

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

Passages are embedded one at a time. With this model that is about twice as fast as in batches, and a passage's vector
does not depend on which others were in its batch.

## Several products

`retrieval/library.py` sits above the single searches. It chooses the knowledge bases
([rules](MCP-REFERENCE.md#which-knowledge-base-is-searched)), searches each one separately, and keeps the results apart.

It looks at the disk on every call, so a sync, a rollback or a new knowledge base takes effect at the next search. An
index is opened on first use. If one knowledge base is damaged, the others keep working.

**Low relevance.** If the best passage is less similar to the question than `relevance_cutoff` (default 0.65; set in
`kb.json`), the results carry a warning. MuleSoft uses 0.7. Informatica uses 0.72 since its corpus grew: chosen on one
set of questions and confirmed on questions written afterwards (warned about 13 of 31 close but off-topic questions instead
of 8, with 2 wrong warnings in 164). To calibrate: add questions the documentation cannot
answer to `evaluation.jsonl`, with an empty `expect`, and compare with `kb test`. A question whose exact name, such as
`MY_SETTING`, is in the results is never warned about. Questions may also record an `area`, and expected passages a `why`,
for people reading the results; `kb test` does not use them.

The **MCP server** and the **`kb` command** (`interfaces/`) are two thin ways into the same code, and give the same
results. The MCP server has no dependencies of its own, reads only, and never uses the network.

## Decisions

| Decision | Reason |
|---|---|
| Convert Informatica's index, do not rebuild it | A rebuild gives slightly different vectors. A converted index can be proven identical |
| Never guess the knowledge base | A wrong guess gives a confident answer about the wrong product |
| `.mcp.json` uses `--no-sync` | Otherwise opening a second session after an update tries to replace a program in use, and Windows refuses |
| `.mcp.json` starts Python, not a program of our own | Windows locks a running program, which would block updates |
| One MCP server, not one per product | One thing to set up; comparing products needs only one search |
| Packages hold an index, not the engine | Updating knowledge then needs no new software, and a package cannot run anything |
| No option to force a refused package | Every refusal protects something. `kb rollback` covers going back |
| The user approves each web source, after seeing it | A wrong address could bring in thousands of pages |
| No crawling: only pages that a list names | The number of pages is known before, and removed pages are recognized |
| Cite the page, not the heading | Sites make heading addresses in different ways; a guessed one may lead nowhere |
| Warn about low relevance, never hide results | The warning is not certain enough to decide |
