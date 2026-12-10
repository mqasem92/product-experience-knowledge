# Knowledge Engine

Search product documentation on your own computer, from Claude Code or the command line. Answers cite the document and
page, or the web page. Searching sends nothing to the internet.

One engine serves any number of **knowledge bases**. Each is a folder for one product, with its own documents and
index. The engine itself contains nothing about any product.

**Status: Phase 5 of 6.** There are two knowledge bases: Informatica, from PDF guides, and MuleSoft, from its website.

## Install

You need [uv](https://docs.astral.sh/uv/). **Close Claude Code first**, then:

```
git clone https://github.com/mqasem92/product-experience-knowledge.git
cd product-experience-knowledge
uv sync
uv run kb fetch-model
```

Documents and indexes are **not** in Git. Restore `documents/`, `versions/` and `current.json` of each knowledge base
from your backup into `knowledge-bases/<name>/`. Then check: `uv run kb doctor`

## Use

**In Claude Code**, opened in this folder, just ask: *"In Informatica, how do I set up a proxy for the Secure Agent?"*
Approve the `product-knowledge` server the first time.

**On the command line:**

```
uv run kb search "configure proxy for the secure agent"
uv run kb status                                         knowledge bases and their health
uv run kb sync informatica                               after adding or changing documents
uv run kb export informatica                             to use it elsewhere
```

The [user guide](docs/USER-GUIDE.md) covers the rest. `uv run kb <command> --help` lists all options.

## Documentation

| Document | For |
|---|---|
| [User guide](docs/USER-GUIDE.md) | Everyday tasks |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | What messages mean and what to do |
| [Integration guide](docs/INTEGRATION-GUIDE.md) | Using the engine from other projects |
| [Package format](docs/PACKAGE-FORMAT.md) | What is in a knowledge package |
| [MCP reference](docs/MCP-REFERENCE.md) | The tools an assistant uses |
| [Architecture](docs/ARCHITECTURE.md) | How it works and why |
| [Project structure](docs/PROJECT-STRUCTURE.md) | What is where |
| [Development](docs/DEVELOPMENT.md) | Code layout, rules and tests |
| [Known issues](docs/KNOWN-ISSUES.md), [backlog](docs/BACKLOG.md) | What does not work yet; what is next |
| [Changelog](CHANGELOG.md) | What changed |
| [Plan](docs/planning/TARGET-ARCHITECTURE-AND-IMPLEMENTATION-PLAN.md) | The approved plan |
