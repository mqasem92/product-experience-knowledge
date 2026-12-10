# Using Windows and a Mac

Nothing is rebuilt or downloaded again when you change computers. Each has its own copy of the engine and the knowledge
bases, and works offline.

| What | How it gets to the other computer |
|---|---|
| Engine, documentation, test questions | Git |
| Knowledge bases | Packages: one file per product (Informatica 13 MB, MuleSoft 46 MB) |
| PDFs and downloaded web pages | Not needed for searching |

**One rule: each knowledge base is synced on one computer only.** Today that is Windows, for both. The Mac gets packages.

## Set up the Mac

Once, about 15 minutes. You need a Mac with Apple silicon and macOS 14 or later, [Homebrew](https://brew.sh), and the
package files from `dist` on Windows. Bring those with a USB stick or your own cloud storage, into `Downloads`.

**1. Check the Mac.** This must print `arm64`, and a version of 14 or higher:

```
uname -m; sw_vers -productVersion
```

**2. Install the tools.** When `gh` asks, choose *GitHub.com* and *HTTPS*, and let it sign Git in:

```
brew install uv gh
gh auth login
curl -fsSL https://claude.ai/install.sh | bash
```

**3. Install the engine.** Not in Documents or on the Desktop, if iCloud keeps those:

```
mkdir -p ~/dev && cd ~/dev
gh repo clone mqasem92/product-experience-knowledge
cd product-experience-knowledge
uv sync
uv run --no-sync kb fetch-model
```

**4. Install the knowledge bases**, then check them:

```
uv run --no-sync kb install ~/Downloads/informatica-v3.kb.zip
uv run --no-sync kb install ~/Downloads/mulesoft-v2.kb.zip
uv run --no-sync kb doctor
uv run --no-sync kb test informatica
uv run --no-sync kb test mulesoft
```

| Command | Expect |
|---|---|
| `kb doctor` | Both `healthy`, and at the end `No problems found.` For Informatica also *folder not found*: normal, as its PDFs are on Windows |
| `kb test informatica` | In the line `hybrid`, under *top 5*: about 92% |
| `kb test mulesoft` | The same: about 91% |

**5. Try Claude Code**, started from Terminal in this folder:

```
claude
```

Trust the folder and approve `product-knowledge`. `/mcp` must show it as connected. Then ask:

- *"In Informatica, how do I configure a proxy for the Secure Agent?"*
- *"In MuleSoft, when does CloudHub 2.0 apply operating system patches?"*
- *"Compare how Informatica and MuleSoft handle proxies."*

The answers must cite PDF pages for Informatica and web addresses for MuleSoft.

**6. Check that Git sees no changes.** This must print nothing:

```
git status --short
```

## Switch between them

If nothing was synced, there is nothing to do. Just use the other computer.

**After a sync on Windows:**

```
uv run --no-sync kb export informatica
```

Bring the new file from `dist` to the Mac and install it, also while Claude Code is open:

```
uv run --no-sync kb install ~/Downloads/informatica-v4.kb.zip
```

**After the engine changed:** on the other computer, close Claude Code, then `git pull` and `uv sync`.

## Sync on the Mac instead

Move the whole knowledge base, with its documents. Example for Informatica (about 250 MB); MuleSoft is the same.

**1. On Windows**, with Claude Code closed, in the project folder:

```
tar -czf kb-informatica.tgz -C knowledge-bases informatica
```

Bring the file to the Mac, then delete it on Windows.

**2. On the Mac**, with Claude Code closed, in the project folder:

```
mv knowledge-bases/informatica ~/informatica-before
tar -xzf ~/Downloads/kb-informatica.tgz -C knowledge-bases
uv run --no-sync kb sync informatica
```

The last command must say *up to date*. Then `~/informatica-before` can be deleted.

From now on sync Informatica only on the Mac. To move it back, do the same in the other direction. On Windows, move the
old folder aside in step 2 with `Move-Item knowledge-bases\informatica ..\informatica-before`.

## Keep in mind

- **Do not keep `knowledge-bases/` in iCloud, OneDrive or Dropbox.** They may copy an index while it is being written.
  Package files are fine there.
- **If you synced on the wrong computer**, packages are refused there (*is maintained on this computer*). To take the other
  computer's again, for example MuleSoft on the Mac: close Claude Code,
  `rm -rf knowledge-bases/mulesoft/{versions,current.json,sync-state.json}`, and install the package.
- **Searches may differ slightly.** The two processors calculate a little differently. With the 113 answerable test
  questions, as many are answered in the top 5 on both.
- On a Mac, start Claude Code from Terminal. Started otherwise, it may not find `uv`.
