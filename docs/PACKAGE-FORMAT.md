# Package format

`knowledge-package/1`. How to use packages: [user guide](USER-GUIDE.md#share-a-knowledge-base),
[integration guide](INTEGRATION-GUIDE.md#update).

A package is **one version of one knowledge base, in one file**: `informatica-v3.kb.zip`. It holds data only, no
program code. It is an ordinary ZIP file with exactly two entries:

| Entry | Content |
|---|---|
| `manifest.json` | What the package is and what it needs. UTF-8, at most 1 MB |
| `index.sqlite` | The index, byte for byte as published. Its tables: [architecture](ARCHITECTURE.md#the-index-file-schema-2) |

Exporting a version twice with the same engine and settings gives the same file.

## manifest.json

```json
{
  "format": "knowledge-package/1",
  "knowledge_base": {
    "id": "informatica", "uid": "ae9b53cd-5930-4bc5-aa42-2ef2333676ba", "title": "Informatica",
    "description": "…", "aliases": ["IDMC", "CDGC"], "relevance_cutoff": 0.7
  },
  "version": { "number": 3, "published_at": "2026-12-10T21:00:00", "synced_at": "2026-12-06T22:29:37" },
  "requires": { "index_schema": "2", "model_fingerprint": "6c9c6101a956d62d" },
  "content": { "documents": 57, "passages": 9474, "stale_documents": 0, "quality": null,
               "sources": [ { "label": "Product guides", "type": "folder", "url": null } ] },
  "files": { "index.sqlite": { "sha256": "…", "bytes": 33632256 } },
  "made_with": "knowledge-engine 1.0.0"
}
```

| Field | Required | Meaning |
|---|---|---|
| `format` | yes | A change that older engines cannot read gets a new number |
| `knowledge_base.id` | yes | Short name; also the name of its folder |
| `knowledge_base.uid` | yes | Identity. Never changes. Tells apart two knowledge bases with the same name |
| `knowledge_base.title` | yes | The name people use |
| `knowledge_base.description`, `aliases`, `relevance_cutoff` | no | Help choose the knowledge base; threshold for "low relevance" |
| `version.number` | yes | Only ever goes up |
| `requires.index_schema` | yes | Index format the engine must read |
| `requires.model_fingerprint` | yes | Embedding model the engine must have |
| `files` | yes | Checksum and size of the index |
| everything else | no | For information |

Readers ignore fields they do not know.

## What is checked

`kb verify` checks 1 to 5 and installs nothing. `kb install` checks all, in this order. The first failure stops it, and
nothing is changed.

| # | Check | If it fails |
|---|---|---|
| 1 | **It is a package**: format, complete manifest, exactly the two entries | Refused |
| 2 | **Compatible**: index format and embedding model | Refused, naming what is needed |
| 3 | **Intact**: checksum and size of the index | Refused as damaged |
| 4 | **Consistent**: the index belongs to the knowledge base and version the manifest names | Refused |
| 5 | **Sound**: the database passes its checks | Refused as damaged |
| 6 | **Same product**: if a knowledge base with this `id` is there, its `uid` is the same | Refused |
| 7 | **May be updated**: its live version came from a package, not from a sync on this computer | Refused |
| 8 | **Not older**, and not the same version with other content | Refused |

| What is installed | Result |
|---|---|
| Nothing with this `id` | Installed |
| An earlier version | Updated. Versions may be skipped |
| This version, live | Nothing to do |
| This version, but rolled back from | Live again |
| Its `kb.json`, without an index (a fresh Git copy of the project) | The index is restored. Later packages update it, until it is synced there |

## How it is installed

The index is checked in a private folder, placed beside the versions that are there, and made live as the last step. So
a failed or blocked install leaves the old version working, also on Windows with a session open. Running sessions use
the new version at their next search. Three versions are kept.

The result is an ordinary knowledge base with `"installed": true` in its `kb.json`, and no documents. It is updated by
installing the next package, not by syncing. In a copy of this project from Git, the `kb.json` from Git stays as it is.

## Limits

- **Not signed.** The checksum detects damage, not forgery. Install packages only from people you trust.
- **Contains the full text of the documents.** Pass it on only to people who may have them.
- **The index only**, not the original documents or test questions. It is no replacement for a backup.
