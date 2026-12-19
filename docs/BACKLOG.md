# Backlog

Ideas and open work after Release 1.0. None of it is needed to use the engine. The original plan is in the [plan](planning/TARGET-ARCHITECTURE-AND-IMPLEMENTATION-PLAN.md).

## Improvements

| # | What | Why | When |
|---|---|---|---|
| B-2 | Decide whether a full rebuild may score 91% instead of 92% | Needed if the embedding model is ever changed (KI-10) | When it arises |
| B-3 | Detect PDFs damaged in the middle | They may be indexed with text missing (KI-8) | Not planned |
| B-4 | Let removals go ahead in the parts of a source that can be read | One bad zip holds up the rest of its source (KI-9) | Not planned |
| B-5 | Better "low relevance" hint | It misses some questions about similar products (KI-11). Measured in Phase 5: the similarity alone cannot tell similar products apart | When it matters |
| B-6 | HTML files in folders | Web pages are read from the web only | When it arises |
| B-14 | Test questions that do not depend on page numbers | Page moves look like lower quality (KI-12) | When it arises |
| B-15 | Signed packages | Only if packages leave your team (KI-13) | Not planned |
| B-16 | Move a knowledge base you maintain to another computer with one command | Today: copy its folder | Not planned |
| B-17 | Show passages with the same text only once | Repeated reference tables fill up results (KI-17) | When it arises |
| B-7 | Cite the heading on a web page | Citations open the right page, at its top (KI-14) | When it arises |
| B-19 | `--exclude` for folder sources, as for web sources | Today unwanted files must be moved out of the folder by hand (KI-18) | When it arises |
| B-22 | Better search for questions that join two services or vendors, towards 80% in the top 5; then raise its acceptance limit | 68% today (KI-20), and important for the roadmap | Next engine change |
| B-24 | Decide the speed acceptance limit for large knowledge bases, or make keyword search faster | The 60 ms limit fails for Informatica on a busy computer (KI-21) | Before the next release |
| B-23 | More multi-search cases (10 today) and questions joining two vendors (10 today), so that they can have limits of their own | Groups under 20 questions are guarded loosely | With B-22 |

## For you to do or decide

| # | What |
|---|---|
| B-18 | The Builder phase: move Product Experience Builder to this engine ([steps](INTEGRATION-GUIDE.md#moving-the-builder-from-the-first-engine)) |
| B-11 | Install the Builder fix, [patches/builder-0.2.1](../patches/builder-0.2.1/README.md), when convenient |
| B-12 | Keep a backup somewhere other than this computer. The documents and index are not in Git |
| B-13 | Check whether vendor documentation may be passed on, before any package leaves your organization |

Done: B-20 (acceptance limits per group of Informatica test questions) and B-21 (Informatica `relevance_cutoff` 0.72), in December 2026. B-1 (references across quarterly editions) and B-8 (packages), in Phase 4. B-9 (online sources), in Phase 5. B-10 (macOS), in Phase 6.
