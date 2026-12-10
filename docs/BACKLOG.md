# Backlog

Work not yet done. The phases themselves are in the [plan](planning/TARGET-ARCHITECTURE-AND-IMPLEMENTATION-PLAN.md).

## Improvements

| # | What | Why | When |
|---|---|---|---|
| B-2 | Decide whether a full rebuild may score 91% instead of 92% | Needed if the embedding model is ever changed (KI-10) | When it arises |
| B-3 | Detect PDFs damaged in the middle | They may be indexed with text missing (KI-8) | Not planned |
| B-4 | Let removals go ahead in the parts of a source that can be read | One bad zip holds up the rest of its source (KI-9) | Not planned |
| B-5 | Better "low relevance" hint | It misses some questions about similar products (KI-11). Measure again with a real second product | Phase 5 |
| B-6 | HTML and plain text files | Only PDF, Markdown and zips of them are read | Phase 5 |
| B-14 | Test questions that do not depend on page numbers | Page moves look like lower quality (KI-12) | When it arises |
| B-15 | Signed packages | Only if packages leave your team (KI-13) | Not planned |
| B-16 | Move a knowledge base you maintain to another computer with one command | Today: copy its folder | Not planned |
| B-7 | Markdown links and heading anchors | Needed to cite the right place on a web page | Phase 5 |

## Already in the plan

| # | What | Phase |
|---|---|---|
| B-9 | Online sources, with your approval of each | 5 |
| B-10 | Test on macOS (KI-7) | 6 |

## For you to do or decide

| # | What |
|---|---|
| B-11 | Install the Builder fix, [patches/builder-0.2.1](../patches/builder-0.2.1/README.md), when convenient |
| B-12 | Keep a backup somewhere other than this computer. The documents and index are not in Git |
| B-13 | Check whether vendor documentation may be passed on, before any package leaves your organization |

Done: B-1 (references across quarterly editions) and B-8 (packages), in Phase 4.
