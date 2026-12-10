# Knowledge Engine patch 0.2.1 for Product Experience Builder

Fixes corrupted text and server crashes on Windows. **Not installed yet:** the Builder has not been changed.

| | |
|---|---|
| Problem | On Windows, 35 passages crash the search server and 4,133 of 9,474 arrive with damaged characters |
| Changes | Engine code only, 0.2.0 to 0.2.1. For review: `engine-0.2.0-to-0.2.1.patch` (do not apply it by hand; use the package) |
| Unchanged | Index (byte-identical, generation 2), model, search results, tools, commands, dependencies |
| Package | `dist/informatica-kb-0.2.1.tar.gz`, 37.5 MB. Not in Git; a copy is in the backup folder |
| Package SHA-256 | `5146b7f1ffedf43f32eba8ac8b25fcda5f0109b0fd6b2e074d7f13893be578a1` |

## Install

1. **Close every Claude Code session**, including any in this project.
   If one stays open, Windows blocks the installation partway (see Troubleshooting).
2. Open PowerShell and run:

   ```powershell
   cd C:\dev\product-experience-builder
   git status --short knowledge
   Copy-Item C:\dev\product-experience-knowledge\dist\informatica-kb-0.2.1.tar.gz workspace\inbox\knowledge\
   node factory/factory.js knowledge
   ```

   `git status` should print nothing. If it lists files, stop: those are uncommitted changes that would be replaced.

3. The last line should include `engine 0.2.1 · verified`, with `generation 2 · 57 documents`.
4. Start Claude Code again.

The Builder's Git will then show 8 changed files and 1 new file (`stdio.py`) under `knowledge/bases/informatica-kb/`.
Commit them there when you are satisfied.

## Check (optional)

Reads all 9,474 passages through the installed server; takes a few minutes. The check belongs to the first engine,
which is now only in Git:

```powershell
cd C:\dev\product-experience-knowledge
cmd /c "git show legacy-docrag-0.2.1:scripts/test_encoding.py > %TEMP%\test_encoding.py"
.venv\Scripts\python $env:TEMP\test_encoding.py C:\dev\product-experience-builder\knowledge\bases\informatica-kb
```

## Roll back

The same steps, with the original package. Close every Claude Code session, then:

```powershell
cd C:\dev\product-experience-builder
Copy-Item C:\dev\product-experience-knowledge\dist\informatica-kb.tar.gz workspace\inbox\knowledge\
node factory/factory.js knowledge
```

The last line should include `engine 0.2.0 · verified`. If you already committed the patch in the Builder, revert that
commit too.

- Original package SHA-256: `87f0f710455b20ef73809ff6bd3e202dc7fe1b3453371163b6af1d91403f0f24`
- Do not use `rag rollback` for this: it restores an index, not the engine.
- The Builder also keeps each replaced engine under `workspace\archive\<date>\knowledge\previous-runtime`.

## Troubleshooting

| What you see | Meaning and fix |
|---|---|
| `NOT installed: EPERM … files in use` | A session is open. **Ignore "the installed knowledge is unchanged"**: part of its Python environment has been removed. No knowledge is lost. Close all sessions and run `node factory/factory.js knowledge` again |
| A folder named `informatica-kb.new` | Left by a blocked installation. The next successful one removes it |
| `uv` cannot download | Its local cache is missing a package. Connect to the internet and run the command again |

## How it was tested

On a scratch copy of the Builder, with the Builder's own installer, on Windows:

| Test | Result |
|---|---|
| Before patching | Defect reproduced: 35 crashes, 4,133 corrupted |
| Install 0.2.1 | Verified; index byte-identical |
| All 9,474 passages through the server | All intact |
| Roll back to 0.2.0 | Verified |
| Install with a session open, then close it and retry | Blocked as described, then succeeded |
| Builder's ecosystem tests with 0.2.1 installed | 2 of 2 pass |
