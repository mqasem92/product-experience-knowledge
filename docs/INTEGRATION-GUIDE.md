# Integration guide

For projects that use this engine, such as Product Experience Builder.

**Available** means implemented and tested. **Planned** means do not build on it yet. Until 1.0, a breaking change may
still happen; it will be listed in the [changelog](../CHANGELOG.md).

## At a glance

| Capability | Status |
|---|---|
| Search through MCP | **Available** |
| Search and status through commands, with JSON | **Available** |
| Passage references that stay valid | **Available** |
| Converting the Builder's old passage numbers | **Available** |
| Installing a knowledge base from a package (`kb install`) | Planned, Phase 4 |
| Exporting packages (`kb export`) and checking them (`kb verify`) | Planned, Phase 4 |
| Installing the engine without Git | Planned, Phase 4 |
| Online documentation sources | Planned, Phase 5 |
| macOS | Planned to be tested, Phase 6 |
| Changing the Builder itself | Separate phase, not scheduled |

**The Builder today** runs its own copy of the first engine, with its own index. Nothing here affects it.

## Today: use the engine where it is

A project on the same computer can use this installation and all its knowledge bases. Two things to know:

- Run commands with `uv run --no-sync --directory <engine>`. Without `--no-sync`, a second session can fail to start on
  Windows.
- Other projects only need to read. Only this project should sync.

### MCP

In the other project's `.mcp.json`, with the engine's real path:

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

Optionally, so Claude Code does not ask each time, in `.claude/settings.json`:

```json
{ "permissions": { "allow": ["mcp__product-knowledge__search_knowledge", "mcp__product-knowledge__read_passage",
                             "mcp__product-knowledge__list_knowledge_bases"] } }
```

Tools, arguments and errors: [MCP reference](MCP-REFERENCE.md). **The text of results is for an assistant to read. Do
not parse it**; use the commands below instead.

### Commands

All accept `--json`. Text is UTF-8.

| Command | Gives |
|---|---|
| `kb status [name] --json` | `[{id, title, version, documents, passages, synced_at, checked_at, bytes, healthy, problems, attention, notes}]` |
| `kb search "…" --in <name> --json` | `{question, results: [{knowledge_base, title, version, low_relevance, error, passages: […]}]}` |
| `kb read <reference> --json` | `{reference, passages: […]}` |
| `kb test <name> --json` | `{knowledge_base, version, questions, modes, relevance_warnings}` |

A passage: `{citation, reference, title, document, url, section, page_start, page_end, anchor, text, score}`.
`score` only orders results within one knowledge base and one search. Repeat `--in` to search several.

| Exit code | Meaning |
|---|---|
| 0 | Success |
| 1 | It did not work, or something needs attention. For `search`: at least one knowledge base could not be searched |
| 2 | Wrong usage |
| 130 | Stopped by the user |

New fields may be added. Ignore those you do not know.

### Settings

| Variable | Meaning |
|---|---|
| `KB_HOME` | Folder that holds the knowledge bases |
| `KB_MODEL` | Folder of the embedding model |
| `KB_THREADS` | Processor threads used for embedding |

## Passage references

`informatica:1ee6eb9fbf-4d1d60583615`: knowledge base, document, passage.

- **Safe to store.** It stays the same for the same text in the same document, on every computer.
- **Never wrong.** If the text was edited, reading it fails with a clear message. It never gives other text.
- Treat it as opaque, and as at most 100 characters.

### Converting the Builder's passage numbers

The first engine used numbers, such as `1926`. Both ways work now:

- **As they are**, with the name in front: `informatica:1926`.
- **Converted**, with `knowledge-bases/informatica/passage-id-map.json`: `{"1926": "informatica:1ee6eb9fbf-…"}`. It covers
  all 9,474, including the 206 the Builder has stored.

## Moving from the first engine

| First engine | Now |
|---|---|
| MCP server `informatica-docs` | `product-knowledge` |
| `search_docs(query)` | `search_knowledge(query, knowledge_bases=["informatica"])` |
| `read_chunk(chunk_id=1926)` | `read_passage(reference="informatica:1926")` |
| `list_documents()` | `list_knowledge_bases(knowledge_base="informatica")` |
| `rag search`, `rag verify` | `kb search`, `kb doctor` |
| `rag apply-update`, `rag export` | `kb install`, `kb export`: planned, Phase 4 |

In the Builder this concerns `.mcp.json`, `.claude/settings.json`, `knowledge/ecosystems.json`,
`factory/standards/shared/PRODUCT-DOCS.md` and the knowledge installer. They are left for the Builder phase.

Until Phase 4, a new package in the **old** format can only be made from the Git tag `legacy-docrag-0.2.1`.

## Planned: packages (Phase 4)

A direction, not yet a contract:

- A package holds one knowledge base version and no program code. Its manifest, `knowledge-package/1`, names the
  knowledge base and the engine and model it needs.
- `kb install` will install it beside the live version and switch last, so a failed or blocked install changes nothing.
- Package requirements PKG-1 to PKG-5 are in [known issues](KNOWN-ISSUES.md).
