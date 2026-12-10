# User guide

Ask Claude Code in plain words, or run the commands yourself in the project folder. Your documents are only ever read,
never changed. If a command is not found, run `uv sync` once with Claude Code closed.

## Ask questions

In Claude Code, opened in this folder, ask in plain words and **name the product**:

- *"In Informatica, how do I restart a failed taskflow?"*
- *"Compare how Informatica and My Product handle proxies."*

With several products installed, Claude searches those you name. If you name none and it is unclear, it asks or searches
several and keeps the answers apart. Claude uses new documents as soon as a sync ends; no restart is needed.

On the command line:

```
uv run --no-sync kb search "restart a failed taskflow" --in informatica
uv run --no-sync kb read informatica:1ee6eb9fbf-4d1d60583615 --neighbors 1
```

`--in` is needed only with several products, and may be repeated. **"Low relevance"** in the results means the
documentation may not cover your question.

## Add or update documents

1. Copy files into the knowledge base's folder, such as `knowledge-bases/informatica/documents/`. Delete or replace old
   ones there. Subfolders become collections, which you can search separately.
2. Run:

   ```
   uv run --no-sync kb sync informatica
   ```

That is all. The sync finds what is new, changed, moved or removed, and works only on that. To look first, without
changing anything, add `--preview`.

From folders it reads **PDF** and **Markdown** files, and zips of them, and lists other files as skipped. From the web it
also reads ordinary web pages.

| Situation | What the sync does |
|---|---|
| Nothing changed | Nothing |
| A file was renamed or moved | Updates its name. Saved references keep working |
| The same file is there twice | Indexes it once |
| A file is damaged, scanned, or open in another program | Reports it and goes on. Its earlier content stays searchable |
| A folder is missing, or a site cannot be reached | Removes nothing |
| More than 3 documents **and** more than a quarter of a folder would go, or all of it | Stops and asks. If it is right: `--accept-removals` |
| Search quality would drop by more than 5 points | Stops and asks. If that is fine: `--accept-lower-quality` |
| You press Ctrl+C, or the computer stops | Nothing changes. Next time, finished work is reused |

You can search during a sync.

### A new quarterly release

Replace the old guides with the new ones, then sync as usual. A new edition is recognized by its name: the same but for
the date, such as `CDI_October2026_Tasks_en.pdf` and `CDI_January2027_Tasks_en.pdf`. Saved references go on working
wherever the text is the same; the others say that it has changed.

- **Remove the old editions.** Otherwise searches find both. Also check inside zips.
- `--preview` lists what would be **replaced**. A guide listed as *removed* and *added* instead was not recognized, because
  its name changed in other ways too. Its old references will be lost.
- If the sync stops because search quality would drop, that may only mean that pages moved: the test questions name
  pages. Check the list of changes before you accept.

## Create a knowledge base

```
uv run --no-sync kb create my-product --title "My Product" --description "What its documents cover"
```

Put documents in the folder it names, then `uv run --no-sync kb sync my-product`. To use a folder elsewhere:

```
uv run --no-sync kb add my-product "D:\My Documents\Product guides"
uv run --no-sync kb remove my-product product-guides
```

### Documentation on the web

Give `kb add` an address instead of a folder. It shows what is there and adds nothing:

```
uv run --no-sync kb add my-product https://docs.example.com/llms.txt
```

Look at the number of pages, then run the same command with `--yes` to approve it, and `kb sync my-product`.

| Address of | What is read |
|---|---|
| an `llms.txt` (best; ask for it at the root of a documentation site) | All pages it lists, also through further `llms.txt` files |
| a sitemap (`.xml`), or a `.txt` file with one address per line | All pages it lists |
| a single page | That page (web page, Markdown or PDF) |

- **Only what you approved is read**: pages in the same folder of the same site as the address you gave. Links to
  elsewhere are never followed.
- **Leave parts out** with `--exclude release-notes`: every address with that folder or page name. May be repeated.
- **Updating** is the same `kb sync`. Only changed pages are indexed again. New pages are included, and pages gone
  from the list are removed, after the same questions as for files.
- **If the site grows** beyond the approved number plus a quarter, the sync leaves that source as it was and says so. Run
  `kb add` again, with the same `--exclude`, to approve the new size.
- To change what is left out, run `kb add` with the same address and the new options. Options not repeated are dropped.
- Searching never needs the internet. Only `kb add` and `kb sync` do.

### Names and descriptions

Titles, descriptions and other names are in the knowledge base's `kb.json`. Good ones help Claude choose the right
product.

A folder can belong to only one knowledge base, so products never mix. Removing one never deletes your files.

## Go back

```
uv run --no-sync kb rollback informatica
```

This returns to the previous version. The live version and the two before it are kept. Your documents do not change, so
**the next sync brings the newer content back**. If a document is the problem, remove it first.

## Share a knowledge base

To use a knowledge base on another computer or in another project, make a **package** of it:

```
uv run --no-sync kb export informatica
```

This writes `dist/informatica-v3.kb.zip` (13 MB). On the other computer, where the engine is installed:

```
uv run --no-sync kb install informatica-v3.kb.zip
```

Install a newer package the same way to update, also while Claude Code is open. `kb rollback` goes back.

- It holds the full text of the documents. Pass it on only to people who may have them.
- An installed knowledge base is for searching. Only the original can be synced.
- It is not a backup: the original documents are not in it.

Setting up another project: [integration guide](INTEGRATION-GUIDE.md).

Your own Windows and Mac: [using two computers](TWO-COMPUTERS.md).

## Back up

Copy the folder `knowledge-bases/` to another disk or computer, after a sync you want to keep. It holds everything that
is not in Git; to restore, copy it back. `downloads/` can be left out.

## Check

| Command | Shows |
|---|---|
| `uv run --no-sync kb status` | All knowledge bases |
| `uv run --no-sync kb status informatica` | Its folders, versions, disk space, and documents that need attention |
| `uv run --no-sync kb test informatica` | How often search finds the right passage, and whether it warns about questions it cannot answer |
| `uv run --no-sync kb doctor` | A thorough check |

Something wrong? See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
