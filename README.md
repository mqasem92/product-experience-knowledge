# Knowledge Engine

Ask questions about product documentation in Claude Code, and get answers that cite the document and page, or the web
page. Everything is stored and searched on your own computer.

One engine serves any number of **knowledge bases**, one per product. Today:

| Knowledge base | From | Documents |
|---|---|---|
| Informatica | PDF guides | 707 |
| MuleSoft | docs.mulesoft.com | 4,140 |

## Quick start

| To | Do |
|---|---|
| **Ask** | Open Claude Code in this folder and ask, naming the product: *"In Informatica, how do I set up a proxy for the Secure Agent?"* |
| **Update documents** * | Put the files in `knowledge-bases/informatica/documents/`, then say *"Sync Informatica"* |
| **Update MuleSoft** * | Say *"Sync MuleSoft"*. It takes at least 5 minutes |
| **Add a product** | Say *"Create a knowledge base for …, from this folder / this address"* |
| **Undo** | Say *"Roll Informatica back"* |
| **Check** | Say *"Are the knowledge bases healthy?"* |

* If you use two computers, only on the one that syncs: [Windows and Mac](docs/TWO-COMPUTERS.md).

Each is also a command, such as `uv run --no-sync kb sync informatica`. The [user guide](docs/USER-GUIDE.md) has them all.

## Install

| Computer | Follow |
|---|---|
| **Mac** (Apple silicon, macOS 14 or later) | [Set up the Mac](docs/TWO-COMPUTERS.md#set-up-the-mac), step by step |
| **Windows 11** | The steps below |
| Others | Not supported: [platform limits](docs/KNOWN-ISSUES.md#platforms) |

The repository is private: sign in to GitHub when asked. You need [uv](https://docs.astral.sh/uv/),
[Git](https://git-scm.com/) and [Claude Code](https://claude.com/claude-code).

```
git clone https://github.com/mqasem92/product-experience-knowledge.git
cd product-experience-knowledge
uv sync
uv run --no-sync kb fetch-model
```

Documents and indexes are **not** in Git. Either install [packages](docs/USER-GUIDE.md#share-a-knowledge-base), or copy
the folder `knowledge-bases/` from your [backup](docs/USER-GUIDE.md#back-up). Then check: `uv run --no-sync kb doctor`

The first time you open Claude Code here, approve the `product-knowledge` server.

**After updating the engine** (`git pull`): close Claude Code and run `uv sync`.

## Documentation

| Document | For |
|---|---|
| [User guide](docs/USER-GUIDE.md) | Everyday tasks |
| [Windows and Mac](docs/TWO-COMPUTERS.md) | Setting up a Mac, bringing knowledge bases over, and switching between both |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | What messages mean and what to do |
| [Integration guide](docs/INTEGRATION-GUIDE.md) | Using the knowledge in other projects |
| [MCP reference](docs/MCP-REFERENCE.md) | The tools an assistant uses |
| [Package format](docs/PACKAGE-FORMAT.md) | What is in a knowledge package |
| [Architecture](docs/ARCHITECTURE.md) | How it works and why |
| [Project structure](docs/PROJECT-STRUCTURE.md) | What is where |
| [Development](docs/DEVELOPMENT.md) | Code layout, rules, tests, releases |
| [Known issues](docs/KNOWN-ISSUES.md), [backlog](docs/BACKLOG.md), [changelog](CHANGELOG.md) | What does not work, what may come, what changed |
