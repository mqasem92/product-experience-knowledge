# Knowledge Engine

Search product documentation on your own computer, from Claude Code or the command line. Answers cite the document and
page. Nothing is sent to the internet.

One engine serves any number of **knowledge bases**. Each is a folder for one product, with its own documents and
index. The engine itself contains nothing about any product.

**Status: Phase 2 of 6.** Today there is one knowledge base, Informatica. Claude Code still uses the first version of
the engine ([docs/PROOF-OF-CONCEPT.md](docs/PROOF-OF-CONCEPT.md)) until Phase 3.

## Install

You need [uv](https://docs.astral.sh/uv/). **Close Claude Code first**, then:

```
git clone https://github.com/mqasem92/product-experience-knowledge.git
cd product-experience-knowledge
uv sync
uv run rag fetch-model
```

Git holds code, settings and test questions. Documents and indexes are **not** in Git. Restore these from your backup:

| Restore | For |
|---|---|
| `knowledge-bases/<name>/versions/` and `current.json` | The `kb` command |
| `index/` and `documents/` | Claude Code, until Phase 3 |

Then check: `uv run kb doctor`

## Use

```
uv run kb status                                        knowledge bases and their health
uv run kb search "configure proxy for the secure agent" search
uv run kb read informatica:1ee6eb9fbf-4d1d60583615      show a passage again
uv run kb test informatica                              measure search quality
uv run kb doctor                                        thorough check of everything
```

With more than one knowledge base, add `--in <name>` to a search. `uv run kb <command> --help` lists all options.

## Add or update documents

Copy files into `documents/`, then:

```
uv run kb sync informatica     updates the kb command
uv run rag index               updates Claude Code; not needed after Phase 3
```

The [user guide](docs/USER-GUIDE.md) covers the rest: previewing, going back, and creating knowledge bases.

## More

| Document | For |
|---|---|
| [docs/USER-GUIDE.md](docs/USER-GUIDE.md) | Everyday tasks |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | What messages mean and what to do |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it works and why |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Code layout, rules and tests |
| [docs/KNOWN-ISSUES.md](docs/KNOWN-ISSUES.md) | What does not work yet, and when it will |
| [CHANGELOG.md](CHANGELOG.md) | What changed |
| [TARGET-ARCHITECTURE-AND-IMPLEMENTATION-PLAN.md](TARGET-ARCHITECTURE-AND-IMPLEMENTATION-PLAN.md) | The approved plan |
