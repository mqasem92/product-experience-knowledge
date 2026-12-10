# Known issues

| # | Issue | Affects | Fixed in |
|---|---|---|---|
| [KI-1](#ki-1-misleading-message-when-an-install-is-blocked-on-windows) | Misleading message when an install is blocked on Windows | Builder | Phase 4 here; Builder phase there |
| KI-2 | Updating an index in use fails on Windows ("index file is locked"). Close all Claude Code sessions and retry | First engine | Phase 3, when it is removed. The new version layout does not have this problem |
| KI-3 | `rag index --full` skips the check that stops a mass deletion. Do not use it if documents are missing | First engine | Phase 3, when it is removed. `kb sync` does not have this problem |
| KI-4 | `scripts/test_incremental.py` and `scripts/test_bundle.py` stop on Windows because of KI-2 and unclosed files. `test_bundle.py` also tests the old 0.2.0 package unless given another | First engine | Phase 3, removed with it |
| KI-5 | There are two indexes: `kb sync` updates the `kb` command's, `rag index` updates Claude Code's | Both | Phase 3 |
| KI-6 | If one file in a source is renamed **and** edited, references to it are lost | `kb` | By design |
| KI-8 | A PDF damaged in the middle, but with its end in place, may be indexed with text missing | `kb` | Not planned |
| KI-9 | While a zip or subfolder cannot be opened, nothing is removed from that source | `kb` | By design |
| KI-7 | Not tested on macOS | `kb` | Phase 6 |

## KI-1: Misleading message when an install is blocked on Windows

**What happens.** If the Builder installs a knowledge package while a Claude Code session has the old one open, Windows
blocks it partway. The Builder reports `NOT installed: EPERM` and "the installed knowledge is unchanged". That is wrong:
part of the old package's Python environment has already been deleted, so its search stops working. No knowledge is lost.

**What to do.** Close every Claude Code session and run `node factory/factory.js knowledge` again.

**Cause.** The installer deletes the old folder before the new one is in place, and reports failure without checking
what it has already changed.

**Required of our package manager (Phase 4):**

| # | Requirement |
|---|---|
| PKG-1 | Install beside the old version and switch last, so a blocked install leaves the old one working |
| PKG-2 | Check for files in use **before** changing anything |
| PKG-3 | After a failure, report the state actually found on disk, never an assumed one |
| PKG-4 | The message names the cause and the next step ("close Claude Code and run … again") |
| PKG-5 | A Windows test installs while a session is open and checks both the result and the message |

The Builder's own installer is outside this project and is to be corrected in the Builder phase.
