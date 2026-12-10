# Known issues

What does not work well today. What is to be done about it, and other future work, is in the [backlog](BACKLOG.md).

| # | Issue | Fixed in |
|---|---|---|
| [KI-1](#ki-1-misleading-message-when-an-install-is-blocked-on-windows) | Product Experience Builder shows a misleading message when an install is blocked on Windows | Not a problem of this engine. Builder phase |
| KI-6 | A new edition of a guide loses references to passages whose text changed, and all of them if its name changed in more than the date | By design |
| KI-12 | Test questions name pages. If a new edition moves pages, search quality seems to drop although it has not | [B-14](BACKLOG.md) |
| KI-13 | Packages are not signed: a checksum detects damage, not forgery | [B-15](BACKLOG.md) |
| KI-7 | Not tested on macOS | Phase 6 |
| KI-8 | A PDF damaged in the middle, but with its end in place, may be indexed with text missing | [B-3](BACKLOG.md) |
| KI-9 | While a zip or subfolder cannot be opened, nothing is removed from that source | By design; [B-4](BACKLOG.md) |
| KI-10 | Rebuilding the Informatica index from nothing scores 91% instead of 92%: vectors made now differ slightly. A normal sync keeps the existing ones | [B-2](BACKLOG.md) |
| KI-11 | The "low relevance" hint recognizes unrelated subjects, but misses many questions about *similar* products: for MuleSoft, 6 of 7. It can also wrongly appear, above all for one-word searches | [B-5](BACKLOG.md) |

| KI-14 | Citations of web pages open the page, not the heading | [B-7](BACKLOG.md) |
| KI-15 | Checking a large site for changes takes minutes even if nothing changed (MuleSoft: 5), because every guide is asked about | By design: polite, and seldom needed |
| KI-16 | Text in pictures and diagrams is not read | Not planned |
| KI-17 | Connector reference pages repeat the same parameter tables, so some results look alike (15% of MuleSoft's passages) | [B-17](BACKLOG.md) |

Resolved with the first engine in Phase 3: KI-2 to KI-5.

## KI-1: Misleading message when an install is blocked on Windows

**What happens.** If the Builder installs a knowledge package while a Claude Code session has the old one open, Windows
blocks it partway. The Builder reports `NOT installed: EPERM` and "the installed knowledge is unchanged". That is wrong:
part of the old package's Python environment has already been deleted, so its search stops working. No knowledge is lost.

**What to do.** Close every Claude Code session and run `node factory/factory.js knowledge` again.

**Cause.** The installer deletes the old folder before the new one is in place, and reports failure without checking
what it has already changed.

**Required of our package manager. All met in Phase 4:**

| # | Requirement |
|---|---|
| PKG-1 | Install beside the old version and switch last, so a blocked install leaves the old one working |
| PKG-2 | Check for files in use **before** changing anything. Met by never replacing a file that may be in use |
| PKG-3 | After a failure, report the state actually found on disk, never an assumed one |
| PKG-4 | The message names the cause and the next step ("close Claude Code and run … again") |
| PKG-5 | A Windows test installs while a session is open and checks both the result and the message |

The Builder's own installer is outside this project and is to be corrected in the Builder phase.
