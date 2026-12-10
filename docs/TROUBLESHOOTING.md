# Troubleshooting

Start with `uv run --no-sync kb doctor`.

| Message | Cause and fix |
|---|---|
| `is incomplete: its end is missing` | The PDF was only partly copied or downloaded. Copy it again and sync |
| `has almost no text` | The PDF holds pictures of pages. Get a version with real text |
| `is password-protected` | Save a copy without the password |
| `is not UTF-8 text` | Open the Markdown file in an editor and save it as UTF-8 |
| `cannot be opened` | Close the program that uses the file, and sync again |
| `folder not found` | Reconnect the drive or restore the folder. Nothing was removed. Normal if the documents are on your other computer |
| `could not be listed completely` | A zip or subfolder is damaged. Until you fix or remove it, documents you delete from that source stay searchable |
| `could not be downloaded` | The site or the connection had a problem. Earlier content stays searchable. Sync again later |
| `robots.txt does not allow` | The site does not want programs to read that address. There is no way around it: look for another address, such as an `llms.txt` |
| `is not to be used by AI assistants` | The site says so. Ask its owner, or use files you may use |
| `you approved up to` | The site now lists many more pages. Run `kb add` again to look and approve |
| `lists no pages` | The address is wrong, or the site changed. Nothing was removed |
| `outside the approved` | The site sends visitors elsewhere. Add that address instead, if you trust it |
| `is not a public address` | Only sites on the public internet can be added. For others, download the files and add their folder |
| `this would remove … documents` | Usually a missing folder. If it is right, add `--accept-removals` |
| `search quality would drop` | Expected if you removed documents that test questions ask about: add `--accept-lower-quality`. Otherwise check what changed with `--preview` |
| `is being changed by another command` | Another sync is running. Wait for it |
| `has changed since it was referenced` | That text was edited. Search again |
| `is kept, because its next edition could not be read` | The new guide is damaged. Copy it again and sync |
| `the package is damaged` | Copy or download it again |
| `the package uses index format …` or `another embedding model` | The two sides have different engine versions. Update the older one |
| `the package is for another knowledge base that is also called …` | Two products have the same name. Ask whoever made the package |
| `is maintained on this computer` | You sync this one on this computer, so packages cannot overwrite it. With two computers: [see here](TWO-COMPUTERS.md#keep-in-mind) |
| `came in a package` | It cannot be synced. Install a newer package |
| `could not be installed completely` | The message says which version is live now. Close Claude Code and install again |
| `current.json is damaged` | Run the `kb rollback` command in the message |
| `version … cannot be used` | Run `kb rollback`, or `kb sync <name> --rebuild` (Informatica: about 6 minutes) |
| `which knowledge base?` | Name the product: in Claude Code in your question, on the command line with `--in <name>` |
| `Low relevance` | The documentation may not cover this. Rephrase with the product's own terms, or check that its documents are there |
| `Access is denied` or `Failed to install` from uv | Claude Code is open. Close every session, run `uv sync`, and try again |
| `the embedding model is not installed` | `uv run --no-sync kb fetch-model` |
| Claude Code has no `product-knowledge` tools | Start Claude Code in the project folder and approve the server. On a Mac, start it from Terminal. Check with `claude mcp list`. If it failed: close Claude Code, run `uv sync`, and start again |
| `product-knowledge` is connected but has no knowledge bases | In another project: `KB_HOME` in its `.mcp.json` must be a full path |
| Claude Code does not find a document you synced | Check that the sync reported it: `uv run --no-sync kb status <name>`. Then ask again, naming the product |
| `kb` is not recognized, or `No module named …` | Close every Claude Code session and run `uv sync`. Needed once after installing or updating |
