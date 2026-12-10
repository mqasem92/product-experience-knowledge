# User guide

Run commands in the project folder, as `uv run kb …`, or ask Claude Code in plain words. Your documents are only ever
read, never changed.

## Ask questions

In Claude Code, opened in this folder, ask in plain words and **name the product**:

- *"In Informatica, how do I restart a failed taskflow?"*
- *"Compare how Informatica and My Product handle proxies."*

With several products installed, Claude searches those you name. If you name none and it is unclear, it asks or searches
several and keeps the answers apart. Claude uses new documents as soon as a sync ends; no restart is needed.

On the command line:

```
uv run kb search "restart a failed taskflow" --in informatica
uv run kb read informatica:1ee6eb9fbf-4d1d60583615 --neighbors 1
```

`--in` is needed only with several products, and may be repeated. **"Low relevance"** in the results means the
documentation may not cover your question.

## Add or update documents

1. Copy files into the knowledge base's folder, such as `knowledge-bases/informatica/documents/`. Delete or replace old
   ones there. Subfolders become collections, which you can search separately.
2. Run:

   ```
   uv run kb sync informatica
   ```

That is all. The sync finds what is new, changed, moved or removed, and works only on that. To look first, without
changing anything, add `--preview`.

It reads **PDF** and **Markdown** files, and zips of them. It lists other files as skipped.

| Situation | What the sync does |
|---|---|
| Nothing changed | Nothing |
| A file was renamed or moved | Updates its name. Saved references keep working |
| The same file is there twice | Indexes it once |
| A file is damaged, scanned, or open in another program | Reports it and goes on. Its earlier content stays searchable |
| A folder is missing (a drive is not connected) | Removes nothing |
| More than 3 documents **and** more than a quarter of a folder would go, or all of it | Stops and asks. If it is right: `--accept-removals` |
| Search quality would drop by more than 5 points | Stops and asks. If that is fine: `--accept-lower-quality` |
| You press Ctrl+C, or the computer stops | Nothing changes. Next time, finished work is reused |

You can search during a sync.

## Create a knowledge base

```
uv run kb create my-product --title "My Product" --description "What its documents cover"
```

Put documents in the folder it names, then `uv run kb sync my-product`. To use a folder elsewhere:

```
uv run kb add my-product "D:\My Documents\Product guides"
uv run kb remove my-product product-guides
```

Titles, descriptions and other names are in the knowledge base's `kb.json`. Good ones help Claude choose the right
product.

A folder can belong to only one knowledge base, so products never mix. Removing one never deletes your files.

## Go back

```
uv run kb rollback informatica
```

This returns to the previous version. The live version and the two before it are kept. Your documents do not change, so
**the next sync brings the newer content back**. If a document is the problem, remove it first.

## Check

| Command | Shows |
|---|---|
| `uv run kb status` | All knowledge bases |
| `uv run kb status informatica` | Its folders, versions, disk space, and documents that need attention |
| `uv run kb test informatica` | How often search finds the right passage, and whether it warns about questions it cannot answer |
| `uv run kb doctor` | A thorough check |

Something wrong? See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
