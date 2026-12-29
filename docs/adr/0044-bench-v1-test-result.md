# ADR-0044: The bench-v1 test split, run once: Phase 6 result

- **Status:** Accepted (your decision, 2026-10-29: "run the frozen bench-v1 test split once
  (--final) with the current settings and report it as it comes, to close Phase 6")
- **Date:** 2026-10-29

## What was run

- **When:** 2026-10-29, logged in `var/eval-runs.log` as `--final bench-v1-test.jsonl`. It is the
  only run of this split; the split is now **spent**.
- **The inputs:** the manifest matched `eval/manifests/FROZEN`, and all 210 files matched their
  sha256.
- **The settings:** the same as the dev baseline (config sha256 `901c81ef…`): DMY dates, LLM
  off, today fixed at 2026-12-31, the E32 calibrator, threshold 0.925. Nothing was changed after
  seeing the results.

## Results, as they came

| | bench-v1 dev (after E32) | **bench-v1 test** |
|---|---|---|
| Documents (files) | 213 (190) | **227 (210)** |
| Accepted | 105 | **99** (43.6%) |
| **Accepted with anything wrong** (field, type, split, quantity) | 0 | **0** (95% upper bound 3.0%) |
| Files split exactly right | 190/190 | **210/210** |
| Routed to the right type | 213/213 | **227/227** |
| Look-alikes accepted | 0 | **0** |
| Line items verified but wrong | 0 | **1** |
| Micro F1 | 0.949 | **0.928** [0.909, 0.946] |
| Calibration: ECE / AUROC | 0.009 / 0.820 | **0.016 / 0.749** |
| Wrong among fields kept at 0.925 | 11 (0.8%) | **28 (2.0%)** |

**Familiar vs held-out layouts** (the honest measure of how much the rules know our generators):

| | Documents | Accepted | Accepted wrong | Micro F1 |
|---|---|---|---|---|
| Familiar (as in dev) | 207 | 99 | 0 | 0.948 |
| **Held-out (never seen)** | 20 | 0 | 0 | **0.696** |

- **Safety held:** all 50 wrong values in the run went to review (39) or retake (11).
- **The held-out layouts fail safely, but they fail.**
  - Unknown labels leave fields missing: "Net total", "Total due", "Memo no.", "Dispatch no",
    "Dispatched", "Units shipped". A missing required field sends the document to review.
  - Three wrong values were produced:
    - the credit memo's **original invoice number taken as its own number** (the bare word
      "invoice" in "Ref. invoice" read as a number label);
    - the dispatch note's supplier read as "Dispatched 11/10/2026";
    - the dispatch note's quantities wrong, because the quantity column comes first.
  - The confidence model gave some of these high scores. Only the required-field rule and the
    quantity rules stopped them.
- **Calibration:**
  - the 0.5% target is **not met on the test split as run (2.0%)**;
  - the wrong values kept come largely from the tampered text layers (left out of calibration by
    decision, ADR-0041) and the held-out layouts;
  - the threshold is a second line of defence; the rules are the first, and they held.
- **"Line items verified but wrong: 1":** the saved report does not say which document. The
  harness keeps no per-document item results, and finding out would mean running the test again,
  so it stays unknown. It was not counted as accepted wrong.

## Consequences

- **Phase 6 is closed.** The headline claim, with its limits: on 227 synthetic documents never
  used for tuning, **0 of 99 accepted documents had a wrong field, type, split or delivered
  quantity** (95% upper bound 3.0%). Unfamiliar layouts are read much worse (F1 0.70), and they are
  sent to review, not accepted.
- **What not to do:** tune the rules on the held-out layouts. They are spent too. Fixing their
  labels now and measuring on them again would hide the generalisation gap. Any fix needs new
  unseen layouts (bench-v2) to be measured honestly.
- **Follow-ups:**
  - the harness should save per-document item outcomes, so a verified-but-wrong list can be
    traced. **Done 2026-10-29:** the report's `items` section lists, per document with gold items,
    its status and the rows that differ, and the Markdown names every verified-but-wrong list. It
    applies to future runs; the spent test run's one case stays untraced (not rerun);
  - the generalisation gap (labels learned from data, the LLM in fill mode, real documents) is
    the main open quality problem, and Phase 5 (fine-tuning) addresses it.
