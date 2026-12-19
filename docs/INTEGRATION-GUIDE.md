# Integration guide

How another project, such as Product Experience Builder, gets product knowledge from this engine. This page is all you
need; links lead to details.

1. [How it fits together](#how-it-fits-together)
2. [Set up](#set-up)
3. [Let an assistant search](#let-an-assistant-search)
4. [Update](#update)
5. [Compatibility](#compatibility)
6. [Use from a program](#use-from-a-program)
7. [Passage references](#passage-references)
8. [Problems](#problems)
9. [Moving the Builder from the first engine](#moving-the-builder-from-the-first-engine)

Everything here is available and tested, except where marked *planned*.

## How it fits together

| Part | What it is | Changes |
|---|---|---|
| **Engine** | The program. Contains nothing about any product. About 170 MB with Python packages and model | Rarely |
| **Knowledge package** | One product, in one file, such as `informatica-v4.kb.zip`. Data only, no program | With the documentation |
| **Knowledge bases folder** | Where a project's packages are installed. One subfolder per product. Named by `KB_HOME` | By installing packages |
| **MCP server** | `product-knowledge`. Lets an assistant search all products in that folder | |

One engine, one MCP server, any number of products. Adding a product is installing one more package; nothing else in
the project changes.

Two ways to set up:

| | A. Own installation | B. Share this one |
|---|---|---|
| For | Another computer or person, or a project that decides itself when its knowledge changes. **Right for the Builder** | A quick start on the same computer |
| Knowledge | Packages, in the project's own folder | Whatever is synced in this project |

## Set up

### A. Own installation

You need [uv](https://docs.astral.sh/uv/), [Git](https://git-scm.com/), access to the repository, and the internet,
once. Afterwards everything works offline. The examples use three folders; put them where you like:

| | Example |
|---|---|
| Engine | `C:/knowledge-engine` |
| Packages you were given | `C:/packages` |
| The project's knowledge bases | `C:/my-project/knowledge` (do not add it to Git) |

**1. Install the engine**

```
git clone https://github.com/mqasem92/product-experience-knowledge.git C:/knowledge-engine
cd C:/knowledge-engine
uv sync --no-dev
uv run --no-sync kb fetch-model
```

**2. Install the packages**, in the same terminal. Always give full paths:

```powershell
$env:KB_HOME = "C:/my-project/knowledge"
uv run --no-sync kb install C:/packages/informatica-v4.kb.zip
uv run --no-sync kb install C:/packages/mulesoft-v2.kb.zip
uv run --no-sync kb doctor
```

On macOS the first line is `export KB_HOME=/Users/me/my-project/knowledge`. `doctor` must end with
`No problems found.` and list each product.

**3. Connect the assistant.** Put this in the project's `.mcp.json`, with your folders:

```json
{
  "mcpServers": {
    "product-knowledge": {
      "command": "uv",
      "args": ["run", "--quiet", "--no-sync", "--directory", "C:/knowledge-engine",
               "python", "-m", "knowledge_engine.interfaces.mcp"],
      "env": { "KB_HOME": "C:/my-project/knowledge" }
    }
  }
}
```

Keep `--no-sync`: without it, a second session can fail to start on Windows. **`KB_HOME` must be a full path here**: a relative
one would start from the engine's folder, and the server would connect but find no knowledge bases.

**4. Allow the tools**, so that Claude Code does not ask each time, in `.claude/settings.json`:

```json
{
  "enabledMcpjsonServers": ["product-knowledge"],
  "permissions": { "allow": ["mcp__product-knowledge__search_knowledge", "mcp__product-knowledge__read_passage",
                             "mcp__product-knowledge__list_knowledge_bases"] }
}
```

**5. Check.** Start Claude Code in the project and ask: *"Which knowledge bases are there?"*

### B. Share this installation

Only steps 3 to 5, with the path of this project (`C:/dev/product-experience-knowledge`) and without `env`. The project
then sees every sync at once.

## Let an assistant search

| Tool | Use |
|---|---|
| `search_knowledge(query, knowledge_bases)` | Find passages. Name one product, or up to four to compare them |
| `read_passage(reference)` | More text around a result |
| `list_knowledge_bases()` | What is installed |

All arguments: [MCP reference](MCP-REFERENCE.md).

**Which product is searched** is never guessed. The assistant names it, by id, title or alias (`informatica`, `IDMC`).
If it names none, the server uses the only one there is, or those that the question mentions. Otherwise it searches
nothing and asks. Results for several products come under separate headings and are never mixed.

The server tells the assistant how to use the tools and what is installed, so **no further instructions are needed**. A
project that works on one product should still say so, for example in its `CLAUDE.md`:

```
For facts about the product, use search_knowledge with knowledge_bases=["informatica"]. Answer only from the passages
and cite them. If they do not answer the question, or the result says "Low relevance" and they do not fit, say that the
documentation does not cover it.
```

A project for several products, such as the Builder, keeps the id of each in its own data and passes it on.

*Available.* **A question with several parts gets one search per part.** Measured on Informatica in December 2026, a
question such as "write a data quality rule and offer it as an API" found every part in 1 of 10 cases when asked as a
whole, and in 7 of 10 when each part was searched on its own. A project's instructions can say so:

```
If a question combines several tasks, services or products, search once for each, naming the product each time.
```

**Results are text for an assistant to read. Do not parse them**; a program uses [commands](#use-from-a-program).

## Update

| To | Do | Restart? |
|---|---|---|
| Update a product, or add one | `kb install <package>` | No. Sessions use it at their next search |
| Go back | `kb rollback <name>`; forward again: install the package again | No |
| Remove a product | Close Claude Code, then delete its folder in `KB_HOME` | Yes |
| Update the engine | Close Claude Code. In the engine's folder: `git pull`, then `uv sync --no-dev` | Yes |

Run `kb` in the engine's folder as `uv run --no-sync kb …`, with `KB_HOME` set, as in step 2.

- **An update cannot break what works.** A package is checked completely first. If it does not fit, or Windows blocks
  it, the old version stays in use.
- **Products are independent.** Updating one does not touch the others.
- **Versions may be skipped**; installing the same one twice does nothing; an older one is refused.
- **Update the engine first** when both are due: an older engine may refuse a newer package.
- After an update, [check stored references](#passage-references).

Packages are made where the documents are maintained, with `kb export <name>`.

## Compatibility

Release 1.0:

| | |
|---|---|
| Package format | `knowledge-package/1` |
| Index format | 2 |
| Embedding model | bge-small-en-v1.5, fingerprint `6c9c6101a956d62d` |
| MCP | Standard input and output; protocol 2024-11-05 to 2025-11-25 |
| Python | 3.12 or later; uv installs it |
| Windows | Windows 11, x64: fully tested |
| Mac with Apple silicon, macOS 14 or later | Tested with macOS 15, also with packages from Windows. [Details](KNOWN-ISSUES.md#platforms) |
| Mac with Intel processor | Does not work: a component is no longer made for it |
| Linux | Not tested |

**When an engine and a package do not fit**, `kb install` and `kb verify` say which of the two to update and change
nothing. They fit if package format, index format and embedding model are the same. Version numbers of packages count
each product's own updates and say nothing about the engine.

**What stays the same in all 1.x releases:** the MCP tool names and arguments, the commands and JSON fields on this page,
exit codes, and existing passage references. New ones may be added; ignore what you do not know. A package made with one
1.x release installs in later ones, unless the [changelog](../CHANGELOG.md) announces a new format.

The text of MCP results, the tables in the index, and Python modules are **not** covered: do not depend on them.

## Use from a program

```
uv run --quiet --no-sync --directory C:/knowledge-engine kb search "restart a taskflow" --in informatica --json
```

Set `KB_HOME`. Text is UTF-8. A search takes about a second, mostly to start; for many, use the MCP server.

| Command | JSON, with `--json` |
|---|---|
| `kb status [name]` | `[{id, title, version, installed, documents, passages, synced_at, checked_at, bytes, healthy, problems, attention, notes}]` |
| `kb search "…" --in <name>` | `{question, results: [{knowledge_base, title, version, low_relevance, error, passages: […]}]}` |
| `kb read <reference>` | `{reference, passages: […]}` |
| `kb install <package>` | `{id, title, version, previous, changed}`. `changed` is false if that version was live already |
| `kb verify <package>` | `{valid, manifest}` |
| `kb export <name>` | `{package, knowledge_base, version, bytes, sha256}` |
| `kb test <name>` | `{knowledge_base, version, questions, modes, relevance_warnings}` |

A passage: `{citation, reference, title, document, url, section, page_start, page_end, anchor, text, score}`.

| | From files | From the web |
|---|---|---|
| `citation` | `guide.pdf p.3-4`, or `guide.md` | The page's address |
| `document` | File name | The address without the site |
| `url` | `null` | The page's address |
| `page_start`, `page_end` | Pages of a PDF, else `null` | `null` |

`anchor` is always `null` today. `score` only orders results within one knowledge base and one search. Repeat `--in` to
search several.

| Exit code | Meaning |
|---|---|
| 0 | Success |
| 1 | It did not work, or something needs attention. The reason is on standard error, also with `--json` |
| 2 | Wrong usage |
| 130 | Stopped by the user |

**Check the exit code and show the user the message.** It says what is wrong and what to do.

| Setting | Meaning |
|---|---|
| `KB_HOME` | Folder of the knowledge bases. Default: the engine's own |
| `KB_MODEL` | Folder of the embedding model. Default: the engine's own |
| `KB_THREADS` | Processor threads for embedding. Default: up to 8 |

A program may run `kb add <name> <url>` to show a person what a site holds, but only with `--yes` **after that person
agreed**.

## Passage references

`informatica:1ee6eb9fbf-4d1d60583615`: knowledge base, document, passage. Safe to store, for example as the evidence for
a statement. Treat one as opaque, at most 100 characters.

- The same on every computer and in every package.
- **They survive a new edition of a guide**, such as `…_October2026_…` becoming `…_January2027_…`, wherever the passage's
  text is the same. A web page that moves to another address gets new ones.
- **Never wrong.** If the text was edited, reading the reference fails with a message. It never gives other text. So
  **check stored references after each update**: `kb read <reference>` exits with 1 if one is lost.

## Problems

Run `kb doctor` first, with `KB_HOME` set. Every other message: [troubleshooting](TROUBLESHOOTING.md).

| What you see | Cause and fix |
|---|---|
| The assistant has no `product-knowledge` tools | The path in `.mcp.json` is wrong, or `uv sync` was not run. `claude mcp list` shows the state |
| `No knowledge bases`, or a product is missing | `KB_HOME` is not set, or differs between the terminal and `.mcp.json` |
| `there is no package …` | Give the full path |
| `the package uses index format …` or `another embedding model` | Engine and package do not fit. Update the older one |
| `Access is denied` from uv | Claude Code is open. Close every session and try again |

## Moving the Builder from the first engine

*Planned, as a separate phase.* The Builder still runs its own copy of the first engine, `knowledge/bases/informatica-kb`,
with its own index. Nothing here affects it, and nothing is to be changed before that phase.

| First engine | Now |
|---|---|
| MCP server `informatica-docs` | `product-knowledge` |
| `search_docs(query)` | `search_knowledge(query, knowledge_bases=["informatica"])` |
| `read_chunk(chunk_id=1926)` | `read_passage(reference="informatica:1926")` |
| `list_documents()` | `list_knowledge_bases(knowledge_base="informatica")` |
| `rag search` | `kb search` |
| `rag verify` | `kb doctor` for what is installed, `kb verify` for a package |
| `rag export`, `rag apply-update`, `rag rollback` | `kb export`, `kb install`, `kb rollback` |
| One bundle per product, with engine, model and index | The engine, once; then a package per product |

**The complete instructions are in `dist/peb-integration-kit/`** (on this computer, not in Git): every file to change, packages,
checks. In short:

1. Add `/knowledge/bases/*` to the Builder's `.gitignore`, then install the engine and packages as in [A](#a-own-installation).
2. Replace the entry in `.mcp.json` and the tools in `.claude/settings.json`.
3. In `knowledge/ecosystems.json`, `knowledge_engine` names a folder and a server per product. Replace both with the id of the
   knowledge base. A second product then needs only its package and that id.
4. Change the tool names in the Builder's instructions and checks (`PRODUCT-DOCS.md` and wherever `informatica-docs`
   appears). Four more places read the first engine's files: `setup.js`, `workspace.js`, `concepts.js` and `docs.js`.
5. Let the Builder's knowledge command run `kb install`, check the exit code and **show the message**, rather than
   assume the outcome ([KI-1](KNOWN-ISSUES.md)).
6. Stored passage numbers work as `informatica:1926`. Or convert them with
   `knowledge-bases/informatica/passage-id-map.json`: `{"1926": "informatica:1ee6eb9fbf-…"}`. It covers all 9,474.
7. Remove `knowledge/bases/informatica-kb`.

Until then, the Builder's current engine can be repaired with [this patch](../patches/builder-0.2.1/README.md).
