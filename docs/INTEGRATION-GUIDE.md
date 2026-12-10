# Integration guide

For projects that use this engine, such as Product Experience Builder.

**Available** means implemented and tested. **Planned** means do not build on it yet. Until 1.0, a breaking change may
still happen; it will be listed in the [changelog](../CHANGELOG.md).

| Capability | Status |
|---|---|
| Search through MCP | **Available** |
| Search and status through commands, with JSON | **Available** |
| Packages: export, verify, install, update, roll back | **Available** |
| Passage references that stay valid, also across packages and quarterly guides | **Available** |
| Converting the Builder's old passage numbers | **Available** |
| Online documentation sources: `llms.txt`, sitemaps, single pages | **Available** |
| macOS | Planned to be tested, Phase 6 |
| Changing the Builder itself | Separate phase, not scheduled |

**The Builder today** runs its own copy of the first engine, with its own index. Nothing here affects it.

## Choose one of two ways

| | A. Share this installation | B. Own installation, with packages |
|---|---|---|
| For | Another project on the same computer | Another computer or person, or a project that must control its own versions |
| Knowledge bases | The ones here | In a folder of its own, installed from packages |
| Updated | When this project syncs | When it installs a package |
| Setup | One entry in `.mcp.json` | About five minutes |

## A. Share this installation

Add to the other project's `.mcp.json`, with the engine's real path:

```json
{
  "mcpServers": {
    "product-knowledge": {
      "command": "uv",
      "args": ["run", "--quiet", "--no-sync", "--directory", "C:/dev/product-experience-knowledge",
               "python", "-m", "knowledge_engine.interfaces.mcp"]
    }
  }
}
```

Keep `--no-sync`: without it, a second session can fail to start on Windows. Only this project should sync.

## B. Own installation

You need [uv](https://docs.astral.sh/uv/), and the internet once.

**1. Install the engine.** Get its code with Git, or with GitHub's *Download ZIP*. Then, in its folder:

```
uv sync --no-dev
uv run --no-sync kb fetch-model
```

Without internet for the model: copy the folder `models/bge-small-en-v1.5` from another installation.

**2. Choose a folder for the knowledge bases**, outside the engine, and name it in `KB_HOME`. It is created when needed.

**3. Install the packages.** Give their full path:

```powershell
$env:KB_HOME = "C:\my-project\knowledge"
uv run --no-sync --directory C:\knowledge-engine kb install C:\downloads\informatica-v3.kb.zip
uv run --no-sync --directory C:\knowledge-engine kb doctor
```

**4. Add the MCP server** to `.mcp.json` as in A, with the engine's path and `KB_HOME`:

```json
      "env": { "KB_HOME": "C:/my-project/knowledge" }
```

The engine is reinstalled only when it changes: replace its code, close Claude Code, and run `uv sync --no-dev`. The
knowledge bases are not affected.

## Packages

| Task | Command |
|---|---|
| Make a package, where the knowledge base is maintained | `kb export informatica [--to <folder>]` → `informatica-v3.kb.zip` |
| Check one without installing | `kb verify <package>` |
| Install it, or update to it | `kb install <package>` |
| Go back, and forward again | `kb rollback informatica`, then `kb install <package>` again |
| Remove an installed knowledge base | Close Claude Code and delete its folder |

- **Nothing can break halfway.** A package that does not fit, or a blocked install, leaves the old version working.
- **No restart.** Running sessions use a new version at their next search.
- **Running an install twice is safe.** The second does nothing.
- **Packages can be skipped.** Each is complete.
- Both sides need the same index format and embedding model. `kb install` says so if not; then update the engine.

The specification, with every check: [PACKAGE-FORMAT.md](PACKAGE-FORMAT.md).

## MCP

Tools, arguments and errors: [MCP reference](MCP-REFERENCE.md). **The text of results is for an assistant to read. Do
not parse it**; use commands with `--json` instead.

So that Claude Code does not ask each time, in `.claude/settings.json`:

```json
{ "permissions": { "allow": ["mcp__product-knowledge__search_knowledge", "mcp__product-knowledge__read_passage",
                             "mcp__product-knowledge__list_knowledge_bases"] } }
```

## Commands

Run as `uv run --no-sync --directory <engine> kb …`. All accept `--json`. Text is UTF-8.

| Command | JSON |
|---|---|
| `kb status [name]` | `[{id, title, version, installed, documents, passages, synced_at, checked_at, bytes, healthy, problems, attention, notes}]` |
| `kb search "…" --in <name>` | `{question, results: [{knowledge_base, title, version, low_relevance, error, passages: […]}]}` |
| `kb read <reference>` | `{reference, passages: […]}` |
| `kb install <package>` | `{id, title, version, previous, changed}`. `changed` is false if that version was live already |
| `kb verify <package>` | `{valid, manifest}` |
| `kb export <name>` | `{package, knowledge_base, version, bytes, sha256}` |
| `kb test <name>` | `{knowledge_base, version, questions, modes, relevance_warnings}` |

A passage: `{citation, reference, title, document, url, section, page_start, page_end, anchor, text, score}`.
`score` only orders results within one knowledge base and one search. Repeat `--in` to search several.

| Exit code | Meaning |
|---|---|
| 0 | Success |
| 1 | It did not work, or something needs attention. The reason is on standard error, also with `--json` |
| 2 | Wrong usage |
| 130 | Stopped by the user |

New fields may be added. Ignore those you do not know.

| Setting | Meaning |
|---|---|
| `KB_HOME` | Folder that holds the knowledge bases |
| `KB_MODEL` | Folder of the embedding model |
| `KB_THREADS` | Processor threads used for embedding |

## Knowledge from the web

Nothing changes for a project that only searches: the same tools, commands and packages. Know that:

- `citation` and `url` hold the page's address, and `page_start`, `page_end` and `anchor` are `null`.
- `document` is the address without the site, such as `guide/latest/topic`. `section` tells where on the page.
- The project needs no internet. Only the computer that syncs does.
- Pages on the web may change after the last sync. `synced_at` in `kb status --json` tells how old the content is.

To add such a source, see the [user guide](USER-GUIDE.md#documentation-on-the-web). A program may run
`kb add <name> <url>` to show a person what is there, but **only run it with `--yes` after that person agreed**.

## Passage references

`informatica:1ee6eb9fbf-4d1d60583615`: knowledge base, document, passage.

- **Safe to store.** The same on every computer and in every package.
- **They survive a new edition of a guide**, such as `…_October2026_…` becoming `…_January2027_…`, wherever the passage's
  text is the same.
- **A page that moves to another address** gets new references.
- **Never wrong.** If the text was edited, reading it fails with a clear message. It never gives other text. So
  **re-check stored references after each update**: `kb read <reference>` exits with 1 if one is lost.
- Treat them as opaque, and as at most 100 characters.

### Converting the Builder's passage numbers

The first engine used numbers, such as `1926`. Both ways work now:

- **As they are**, with the name in front: `informatica:1926`.
- **Converted**, with `knowledge-bases/informatica/passage-id-map.json`: `{"1926": "informatica:1ee6eb9fbf-…"}`. It covers
  all 9,474, including the 206 the Builder has stored.

## Moving the Builder from the first engine

For the Builder phase. Nothing is to be changed before.

| First engine | Now |
|---|---|
| MCP server `informatica-docs` | `product-knowledge` |
| `search_docs(query)` | `search_knowledge(query, knowledge_bases=["informatica"])` |
| `read_chunk(chunk_id=1926)` | `read_passage(reference="informatica:1926")` |
| `list_documents()` | `list_knowledge_bases(knowledge_base="informatica")` |
| `rag search` | `kb search` |
| `rag verify` | `kb doctor` for what is installed, `kb verify` for a package |
| `rag export`, `rag apply-update`, `rag rollback` | `kb export`, `kb install`, `kb rollback` |
| A bundle with engine, model and index | The engine, once; then packages with only the index |

In the Builder this concerns `.mcp.json`, `.claude/settings.json`, `knowledge/ecosystems.json`,
`factory/standards/shared/PRODUCT-DOCS.md` and the knowledge installer. Its installer should call `kb install`, check the
exit code, and **show the message `kb` gives**, rather than assume the outcome ([KI-1](KNOWN-ISSUES.md)).

Packages in the **old** format can be made only from the Git tag `legacy-docrag-0.2.1`.
