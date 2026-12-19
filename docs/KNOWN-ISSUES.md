# Known issues

What does not work well today. What is to be done about it, and other future work, is in the [backlog](BACKLOG.md).

| # | Issue | Fixed in |
|---|---|---|
| [KI-1](#ki-1-misleading-message-when-an-install-is-blocked-on-windows) | Product Experience Builder shows a misleading message when an install is blocked on Windows | Not a problem of this engine. Builder phase |
| KI-6 | A new edition of a guide loses references to passages whose text changed, and all of them if its name changed in more than the date | By design |
| KI-12 | Test questions name pages. If a new edition moves pages, search quality seems to drop although it has not | [B-14](BACKLOG.md) |
| KI-13 | Packages are not signed: a checksum detects damage, not forgery | [B-15](BACKLOG.md) |
| [KI-7](#platforms) | Macs with Intel processors do not work. macOS 14 and Linux are not tested | By design |
| KI-8 | A PDF damaged in the middle, but with its end in place, may be indexed with text missing | [B-3](BACKLOG.md) |
| KI-9 | While a zip or subfolder cannot be opened, nothing is removed from that source | By design; [B-4](BACKLOG.md) |
| KI-10 | Rebuilding the Informatica index from nothing scores 91% instead of 92%: vectors made now differ slightly. A normal sync keeps the existing ones | [B-2](BACKLOG.md) |
| KI-11 | The "low relevance" hint recognizes unrelated subjects, but misses many questions about *similar* products: for MuleSoft, 6 of 7. It can also wrongly appear, above all for one-word searches | [B-5](BACKLOG.md) |
| KI-14 | Citations of web pages open the page, not the heading | [B-7](BACKLOG.md) |
| KI-15 | Checking a large site for changes takes minutes even if nothing changed (MuleSoft: 5), because every guide is asked about | By design: polite, and seldom needed |
| KI-16 | Text in pictures and diagrams is not read | Not planned |
| KI-17 | Connector reference pages repeat the same parameter tables, so some results look alike (15% of MuleSoft's passages) | [B-17](BACKLOG.md) |
| KI-18 | A folder source reads every file in it; there is no way to leave some out. An old copy of a guide under another name is not recognized as an old edition, and can outrank the current one. Such files must be moved out of `documents/` by hand: for Informatica, 17 `SDI_April2023_*` guides are in `excluded/` | [B-19](BACKLOG.md) |
| KI-19 | Since 650 Informatica guides were added on 2026-12-19, other guides rank first more often: the first 79 test questions answer 67% first and 92% in the top 5 (version 3: 70% and 94%). Genuine losses come from guides about neighbouring products (Supplier 360 and its SAP extension, catalog administration and the access handbook) | [B-22](BACKLOG.md) |
| KI-21 | Informatica searches are slower since version 4 has 3.9 times as many passages: keyword search takes about 37 ms instead of 11. The speed acceptance test (median under 60 ms) passes on an idle computer (whole search about 30 ms) but fails on a busy one: 83 to 90 ms on 2026-12-19, when version 3 also took 46 to 57 ms | [B-24](BACKLOG.md) |
| KI-20 | A question that joins two Informatica services or two vendors, asked in one search, often finds the guide of only one of them: 68% in the top 5 (31 questions), and sibling recipes get confused (Dynamics to ServiceNow, or the reverse). Asked as one search, a question with several parts found all of them in 1 of 10 cases; one search per part, 7 of 10 | [B-22](BACKLOG.md); consumers: one search per part ([integration guide](INTEGRATION-GUIDE.md)) |

Resolved with the first engine in Phase 3: KI-2 to KI-5.

## Platforms

| Platform | State |
|---|---|
| Windows 11, x64 | Fully tested |
| Mac with Apple silicon, macOS 15 | Tested on clean computers: installation, all automatic tests, Claude Code connecting, packages and copied knowledge bases from Windows, and the reverse |
| The same, macOS 26 | Tested: installation and all automatic tests |
| The same, macOS 14 | Should work; not tested |
| Mac with Intel processor | Does not work: the embedding runtime is no longer made for it |
| Linux | Not tested |

- **The real knowledge bases were not yet run on a Mac.** They may not be uploaded to the test computers. Instead the test
  questions were calculated on a Mac and searched here.
- **Macs calculate slightly differently**, so results can differ a little. As many test questions are answered in the top 5
  (Informatica 92%, MuleSoft 91%), but MuleSoft gets 2 wrong "low relevance" warnings in 34 instead of 1. The automatic test
  therefore allows 10%, not 5%.

## KI-1: Misleading message when an install is blocked on Windows

**What happens.** If the Builder installs a knowledge package while a Claude Code session has the old one open, Windows
blocks it partway. The Builder reports `NOT installed: EPERM` and "the installed knowledge is unchanged". That is wrong:
part of the old package's Python environment has already been deleted, so its search stops working. No knowledge is lost.

**What to do.** Close every Claude Code session and run `node factory/factory.js knowledge` again.

**Cause.** The installer deletes the old folder before the new one is in place, and reports failure without checking
what it has already changed.

This engine installs beside the old version and switches last, so it does not have the problem. The Builder's installer is
outside this project and is to be corrected in the Builder phase.
