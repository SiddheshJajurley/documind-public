# Extraction verification: discrepancies, line-item editing, approval protection

Design for milestones E1–E6 (ADR-0072). Status: **approved 2026-11-15**; S1 built (engine, migration 0008).
Backend only. The review page is built by the UI work on `feat/ui-review-workspace`. It reads
the API contract in section 7.

## 1. The case that started it

Development database, extraction `6a32205a…` (`photo-7343.jpg`, a synthetic phone receipt from
`synth/receipt.py`):

| What the system had | Value |
|---|---|
| Row "Garden gloves", amount read from the page | `370` (one token, read by `majority`, agreement 0.75) |
| Row note | `amount_no_decimal_point` (the other rows print cents) |
| Re-read of the amount cell (6 ways) | `579`, `5:70`, `579`, `5:70`, `5.70`, `5.70` → vote **5.70** (4 of 6) |
| Re-read outcome | `no_fit`: the readings could not be fitted to the subtotal with at most 2 switches, so **nothing changed** |
| R-ARITH-001 (items add up to the subtotal) | **`unable_to_evaluate`**: "4 of 15 item rows have no readable amount" |
| Approval blockers | only `rule_failed:*` with outcome `fail` count, so R-ARITH-001 blocked nothing |

The system therefore had three signals that 370 was wrong: the row note, the re-read vote and
an item sum it could not check. None of them reached the approval check. Three gaps caused this:

1. **Evidence is not a verdict.** The row notes and the re-read rows are stored but nothing
   collects them into "this value is probably wrong, and here is why".
2. **"Could not check" passes as "nothing wrong".** `approval_blockers` ignores
   `unable_to_evaluate`, even when the reason is that rows are known to be unreadable.
3. **Nothing can be fixed.** Line items cannot be edited, so the reviewer can only override the
   problem or reject the document.

The same receipt shows why **the majority vote must never be taken as right**:

| Row | Page read | Re-reads | Vote | Other evidence | Probably |
|---|---|---|---|---|---|
| Paper towels | `29:572` | `29:12` ×4, `29.72` ×2 | 29.12 | printed 2 × 14.86 = **29.72** | 29.72: the vote is **wrong** |
| Light bulb | `D9309` | `59.59` ×2, `55.59` ×2 | none (tie) | printed 3 × 18.53 = **55.59** | 55.59 |
| Plasters | `35519` | `35.79` ×4, `35.19` ×2 | 35.79 | 3 × 11.93 = 35.79 | 35.79 |
| Garden gloves | `370` | `5.70` ×4, `579` ×2 | 5.70 | no quantity line | 5.70 |

If the rows take the values in the last column (with 7.53 and 12.72 from the votes, and 7.78 as
printed), the 15 items add up to **274.64, exactly the subtotal**, which R-ARITH-002, R-TAX-001
and R-PAY-001 already confirm. The evidence was there. It was not put together.

## 2. Principles

- **Separate signals, no blended percentage.** Every discrepancy shows its signals side by
  side, each in its own units: OCR agreement of the token (0–1), the calibrated field confidence
  (fields only, ADR-0062), the re-read support ("4 of 6 reads"), and rule outcomes
  (pass / fail / could not check). No score combines them.
- **Severity comes from explicit rules.** Each discrepancy kind has a fixed severity, written in
  the table in section 3 together with the reason. Nothing is learned and no probability is
  computed, so no confidence is invented.
- **Candidates, never corrections.** Alternatives (re-read values, quantity × unit price, the
  other day/month order) are offered with the source of each one and how much supports it. The
  machine value is never changed. A candidate becomes a value only when a person chooses it.
- **A vote is one kind of support, not proof.** A re-read candidate is labelled "4 of 6 reads".
  It is never "verified". Arithmetic support is listed separately ("2 × 14.86 = 29.72"), and the
  two can disagree, as in the Paper towels row.
- **Computed on effective values.** The engine runs on the reviewer's values where they exist,
  as `review.recheck` does. When the value changes, the discrepancy is recomputed and may go
  away. It never closes just because someone clicked something.
- **Extraction does not change.** E1 reads the stored result. It does not change how values are
  extracted or decided, and adds no worker step. The only extraction-side change is E2's extra
  re-read metadata, which is output only and changes no value.

## 3. E1: the discrepancy engine (`src/documind/verification/`)

`discrepancies(result, reviewed, reviewed_items) -> list[Discrepancy]` is a pure function, like
`review.recheck`, computed for every API read and every approval.

### What a discrepancy looks like

```json
{
  "id": "item:m4:amount:lost_decimal",
  "code": "lost_decimal",
  "severity": "critical",
  "target": {"kind": "item", "row": "m4", "line": 4, "attribute": "amount"},
  "message": "Amount 370 has no decimal point while the other rows print cents",
  "why_severity": "A money value that feeds the item sum is probably misread",
  "value": "370",
  "machine_value": "370",
  "also": ["reread_disagrees"],
  "basis": "amount=370",
  "candidates": [
    {"value": "5.70", "supports": [
       {"source": "reread_vote", "detail": "4 of 6 reads", "reads": 4},
       {"source": "sum", "detail": "with this value and the others in the item-sum discrepancy, the 15 rows add up to the subtotal 274.64"}]},
    {"value": "5.79", "supports": [
       {"source": "reread_digits", "detail": "2 of 6 reads as 579 (no decimal point)", "reads": 2}]}
  ],
  "signals": {
    "ocr_agreement": 0.75, "read_by": "majority",
    "confidence": null,
    "rules": [{"rule": "R-ARITH-001", "outcome": "unable_to_evaluate"}],
    "row_notes": ["amount_no_decimal_point"]
  },
  "evidence": [{"role": "amount", "text": "370", "bbox": {"x0": 0.71, "y0": 0.18, "x1": 0.80, "y1": 0.20}}],
  "crop": {"x0": 0.69, "y0": 0.175, "x1": 0.82, "y1": 0.205},
  "status": "open",
  "resolution": null
}
```

- `id` is stable for a document: `<kind>:<row or field>:<attribute>:<code>`. Acknowledgements
  are stored under this id.
- **One critical per row value.** When several conditions hold for the same value, the first
  in the table below is reported, and the others are listed in `also`. A single correction
  closes all of them.
- **Reading discrepancies apply only to the machine's value.** `lost_decimal`,
  `reread_disagrees` and `item_amount_missing` (as a misreading) apply only while the value is
  still the machine's. A value a person typed is their decision, and it is in the audit.
  Arithmetic discrepancies (`qty_price_mismatch`, `items_unbalanced`, `total_mismatch`,
  `date_out_of_range`) always apply, so a wrong correction is still caught.
- **Candidates** have a `value` and `supports`. Each support has a `source` (`reread_vote`,
  `reread_reading`, `reread_digits`, `qty_x_unit_price`, `sum`, `arithmetic`,
  `date_other_order`, `reading`, `decimal_inserted`), a readable `detail`, and `reads` for
  re-read supports. They are ordered by the number of independent kinds of support (re-read,
  arithmetic, sum), then by the number of reads. That order is for display only. A
  decimal-less reading ("579") becomes a candidate only if it repeats and has as many digits as
  the readings that kept their decimal point ("5.70"). "99309" beside "55.59" is a different
  misreading.
- `basis` is what a person's "keep the value" decision refers to: the value for a field or a
  row, or every row's amount for the item sum.
- `value` is the effective value now; `machine_value` is what the machine read. After a
  correction the two differ, and the history shows both.
- `crop` is a box (normalized 0–1, the same frame as every `bbox`) for the UI to cut from
  `page.png`. For a re-read row it is the cell the re-read used (E2). Otherwise it is the union
  of the evidence boxes plus a small margin.

### Discrepancy kinds and their severity

**Critical** means a value that feeds money or a required field is probably wrong, or the
document's own arithmetic cannot be checked because known parts are unreadable. It blocks
approval (E5).

| Code | Fires when | Candidates |
|---|---|---|
| `lost_decimal` | an item amount has the note `amount_no_decimal_point` (the other rows print cents), or a money field's raw text has no decimal point while the document's other amounts have one | re-read vote and readings with the same digits; for fields, the value with a decimal point placed before the last 2 digits, marked `decimal_inserted` |
| `reread_disagrees` | the re-read vote (≥ 2 reads) differs from the effective amount, and the row was not changed by the re-read | the vote, and every other reading given by ≥ 2 reads |
| `qty_price_mismatch` | R-ARITH-003 fails on the effective row | quantity × unit price; the re-read vote, if there is one |
| `item_amount_missing` | a row has no readable amount (`amount_unreadable`); this includes a tied re-read (`vote` null) | quantity × unit price when both were read; every re-read reading |
| `items_unbalanced` | R-ARITH-001 fails, **or** cannot be checked because rows are unreadable, while the target (subtotal, or total) is confirmed by another rule | the *sum-consistent assignment* (below), when there is exactly one |
| `total_mismatch` | R-ARITH-002 fails | subtotal + tax (or subtotal) as computed |
| `date_out_of_range` | R-DATE-001 fails | the other day/month reading, if valid and in range |
| `field_conflict` | a money or required field has status `conflict` (several readings, no rule chose) | each reading |

**Warning**: worth a look. It does not block approval, but the UI shows it.

| Code | Fires when |
|---|---|
| `low_ocr_agreement` | a value token of a money field or an item amount has agreement < 0.75, and nothing critical fires on it. Uncertain tokens are right 93% of the time (ADR-0058), so this is a warning only |
| `low_confidence` | a field's `review.reasons` includes `low_field_confidence` |
| `unexpected_currency_symbol`, `amount_not_multiple_of_unit_price`, `quantity_line_unreadable` | the row note of the same name |
| `tax_mismatch`, `payment_mismatch` | R-TAX-001 / R-PAY-001 fail (warning severity in the rules) |
| `due_date_inconsistent` | R-DATE-002 / R-DATE-003 fail |
| `identifier_unchecked` | a review reason `ocr_document_number_unchecked` (ADR-0064), or an unknown supplier |
| `currency_unclear` | different currencies printed beside amounts, or none read while amounts were |

**Informational**: provenance the reviewer may want to see.

| Code | Fires when |
|---|---|
| `value_from_reread` | the amount was set by the re-read (`amount_reread`, `amount_chosen_by_sum`) |
| `decimal_from_gap` | `decimal_point_from_gap` |
| `quantity_inferred`, `quantity_line_repaired` | the row notes of the same name |
| `inferred_field` | a field with status `inferred` (computed by a named rule) |

The detectors the requirement names map as follows. Lost decimals: `lost_decimal`.
Separator/currency errors: `lost_decimal`, `unexpected_currency_symbol`, `currency_unclear`. Bad
dates: `date_out_of_range`, `due_date_inconsistent`. Supplier misreads: `identifier_unchecked`.
Quantity/price confusion: `qty_price_mismatch`, `amount_not_multiple_of_unit_price`.
Subtotal/total and item-sum mismatches: `total_mismatch`, `items_unbalanced`. Wrong row
associations: `qty_price_mismatch`, plus a new check, `quantity_row_mismatch`, a warning that
fires when a quantity line's product matches the *neighbouring* row's amount but not its own.

### The sum-consistent assignment

When `items_unbalanced` fires and the target is confirmed by R-ARITH-002, R-TAX-001 or
R-PAY-001, the engine looks for assignments of candidate values that make the rows add up to
the target. Only rows with a critical item discrepancy are considered, each limited to its
candidates plus its current value, with at most 4,096 combinations; above that it does not
search. The outcome goes in `sum_search` on the `items_unbalanced` discrepancy (`outcome`: `unique` with
`assignment`, `ambiguous` with `fits`, `none`, `too_many` or `target_unconfirmed`), as found:

- **exactly one** assignment fits: each candidate it uses gets an extra support line,
  `"sum": "with these values the 15 rows add up to the subtotal 274.64"`. It is still only a
  candidate;
- **several** fit: `"sum": "ambiguous"`. No candidate gets sum support;
- **none** fits: no sum support. This is itself a sign that a row is missing or a value has no
  good candidate.

On photo-7343 exactly one assignment fits: 5.70, 7.53, 55.59, 12.72, 35.79 and **29.72**, the
minority reading confirmed by quantity × unit price. That is how the engine can show that a
majority vote is wrong without being told.

### Resolving a discrepancy

A critical discrepancy is resolved in one of two ways:

1. **The value changes** (field or row edit) so the condition no longer holds. Correcting the
   Garden gloves row to 5.70 gives it a decimal point and makes it equal to the vote, so
   `lost_decimal` and `reread_disagrees` stop firing.
   Nothing is stored as a resolution: the discrepancy is recomputed and is simply gone.
2. **A person keeps the value deliberately**, in **one action**. Confirming the value
   (`PATCH …/fields/{name}` or `…/items/{row}` with `confirm: true`) while a critical
   discrepancy is open on it **requires a note**; without one the request is refused with 422
   `note_required`. With a note, the same write resolves every open critical discrepancy on
   that value as `value_is_correct`. Discrepancies about the whole document
   (`items_unbalanced`) have no single value to confirm, so they use
   `POST …/discrepancies/{id}/resolve {resolution: "value_is_correct" | "not_applicable", note}`.
   That endpoint also accepts any other discrepancy. Each resolution records the `basis` it
   was made for. If the value changes later, the resolution no longer applies and the
   discrepancy is open again.

A confirmation without a reason never clears a doubt. A reading confirmed by a person is still
the machine's reading (`is_machine_value`), so its discrepancies stay open until they are
resolved.

The approve endpoint's `overrides` list (failed rules) cannot resolve a discrepancy. Each one is
acknowledged separately, with its own reason.

## 4. E2: source-to-field evidence

Already exposed: fields have `evidence[]` (role, text, bbox, ocr_agreement, read_by) and
`candidates[]`; items have `evidence[]` for every word with its role (`description`, `amount`,
...); `item_reread.rows[]` has `original`, `readings`, `vote` and `used`.

Missing, and added:

- **The re-read cell box and the name of each read.** `RereadRow` gains `cell` (the box that was
  cropped) and the serializer writes `"cell": bbox` and `"reads": ["line", "line_sharp", …]`
  (the names from `READS`, in reading order). This is an output-only change: no value or
  decision changes, and the output schema already allows any object for `item_reread`.
  Extractions made before this change have no `cell`; the engine then uses the amount word's
  box.
- **Per-discrepancy `evidence` and `crop`** (section 3), so the UI does not have to work out
  which boxes matter.
- **Effective rows with provenance** in `review.items` (section 5).

No new image endpoint is needed: `page.png` is already served, and the UI cuts crops from it.

## 5. E3: line-item editing

### Storage (migration 0008, revises 0007; built in S1)

- `extractions.reviewed_items JSONB NOT NULL DEFAULT '{}'`: reviewer rows **beside** the
  machine's (as ADR-0034 does for fields):
  ```json
  {"rows": {
     "m4":  {"reviewed": {"amount": {"value": "5.70", "state": "corrected", "by": "anna", "at": "…", "note": "…"}},
             "computed": []},
     "m11": {"removed": true, "removal": {"by": "…", "at": "…", "note": "duplicate of row 10"}},
     "a1":  {"added": true, "after": "m23", "reviewed": {"description": {"value": "Bag", "state": "corrected", "by": "…"}, …}}
   }, "next_added": 2}
  ```
  Machine rows are `m<line>` (the line index is unique within an extraction); added rows are
  `a<n>`. `result` itself is never written. Each attribute a person set has the same record as
  a reviewed field (value, state, by, at, note), so an item edit is attributed the same way.
- `extractions.resolved_discrepancies JSONB NOT NULL DEFAULT '{}'`: discrepancy id →
  `{basis, kind, by, at, note}`, written by the resolve endpoint (section 3).
- `review_events`: add `machine_value TEXT` (the original machine value, E4) and widen `field`
  from 32 to 64 characters (`line_items[m4].unit_price`, discrepancy ids). Adding a column is
  DDL, so the append-only trigger, which refuses row UPDATE and DELETE, is unaffected.

### Effective rows

`review.items` returns every row with its effective values and where each came from:

```json
{"row": "m4", "line": 4, "origin": "machine", "removed": false, "removal": null,
 "description": "Garden gloves", "quantity": null, "unit_price": null, "tax_rate": null,
 "amount": "5.70",
 "machine": {"description": "Garden gloves", "quantity": null, "unit_price": null, "amount": "370"},
 "reviewed": {"amount": {"value": "5.70", "state": "corrected", "by": "anna", "at": "…", "note": "…"}},
 "computed": [] }
```

`line` is the machine row's line index (it maps to `result.line_items[].line` and its
evidence). It is null for an added row.

### Endpoints (reviewer or admin session; the API key cannot write, as today)

| Method and path | Body | Effect |
|---|---|---|
| `PATCH /v1/extractions/{id}/items/{row}` | `expected_version`, any of `description`, `quantity`, `unit_price`, `amount`, `tax_rate` (strings; `null` clears one), or `confirm`: `true` (every value the machine read) or a list of attributes; `note` | changes only the keys sent. Confirming a value an open critical discrepancy doubts needs a `note` and resolves it in the same write |
| `POST /v1/extractions/{id}/items` | `expected_version`, `after` (row id or null for first), `description` (required), other values, `note` | adds a row: 201, the extraction plus `added_row` |
| `PATCH …/items/{row}` with `removed: true` / `false` | `note` required to remove | removes / restores a row; machine rows are never deleted, only marked |
| `POST /v1/extractions/{id}/discrepancies/{discrepancy_id}/resolve` | `expected_version`, `resolution`, `note` (required) | keeps the value deliberately (section 3) |

All use the same optimistic locking, row lock and 409 rules as field edits. Errors are RFC 9457
problems: 404 `unknown_row` / `unknown_discrepancy`; 422 `note_required`, `invalid_amount`,
`negative_amount`, `invalid_quantity`, `invalid_tax_rate`, `description_required`,
`nothing_to_confirm`, `row_removed`, `one_change`, `no_change`; 409 `version_conflict`,
`already_decided`. A discrepancy id may be sent URL-encoded or raw.

**Changed for rule overrides (ADR-0072):** a critical discrepancy that comes from a failed rule
(`total_mismatch` from R-ARITH-002, `date_out_of_range` from R-DATE-001, `qty_price_mismatch`
from R-ARITH-003) needs its own resolution with a reason as well as the rule override. Before,
the override with a note was enough (ADR-0034). Two older API tests were made stricter to match.

**Parsing:** amounts are decimals with at most 2 decimals; negative amounts are allowed only on
rows whose description or machine amount shows a discount, otherwise refused. Quantities are
positive decimals with at most 3 decimals (weights such as 0.745 kg). The tax rate is a
percentage, 0–100. The description must be non-empty, at most 200 characters.

**Recalculation:** when an edit leaves quantity and unit price set and the amount empty, the
amount becomes quantity × unit price (rounded half up to cents). It is marked in `computed` and
recorded in the event as `computed`. An edit is never refused because the numbers disagree:
the rules run again on the effective rows, so R-ARITH-003 fails visibly (and blocks approval)
until it is fixed or overridden with a note, as ADR-0034 does for fields. The reviewer can type
what is printed even when the receipt's own arithmetic is wrong.

**Consistency on every read:** `recheck` and the discrepancy engine use the effective rows.
R-ARITH-001 and R-ARITH-003 then reflect the corrections, and `items_unbalanced` closes once the
rows add up.

## 6. E4 and E5: audit and approval

**E4.** Every item write appends a `review_events` row. `action` is one of `correct_item`,
`confirm_item`, `add_item`, `remove_item`, `restore_item` or `resolve_discrepancy`. `field` is
e.g. `line_items[m4].amount` or the discrepancy id. `old_value` is the effective value before
the write, `new_value` the value after, and `machine_value` the original reading (370).
`reviewer` comes from the session (the typed name is ignored with accounts, as today). The
timestamp is `created_at` and the reason is `note`. Field edits also fill `machine_value` from
now on. `GET …/events` returns `machine_value`. `export-corrections` adds the machine rows and
the effective rows.

A reason is **required** to remove a row, to resolve a discrepancy by keeping the value, and to
override a failed rule (already required today). It is optional for a correction, because the
value itself says what was wrong. To require it there too, change one line; say so.

**E5.** `approval_blockers` gains:

- `discrepancy_unresolved:<id>` for every open critical discrepancy;
- the effective rows in the rule recheck, so a fixed row unblocks R-ARITH-001.

The approve endpoint computes everything again on the server inside the locked transaction, so
a client cannot approve by skipping the UI. `GET` returns the same blockers for the UI to
display. Who may write is unchanged: reviewer and admin sessions; the API key cannot approve.

## 7. API contract for the UI (additions to `GET /v1/extractions/{id}`)

```
review: {
  fields, values, checks, blockers,            # as today; blockers gain discrepancy_unresolved:<id>
  items: [ effective row … ],                   # section 5
  discrepancies: [ discrepancy … ],             # section 3, critical first, then by page position
  counts: {critical: {open, total}, warning: {open, total}, info: {open, total}},
  verification: {version, kinds}                 # which rules produced the list
}
result.item_reread.rows[].cell, .reads          # E2 (new extractions only)
```

- **Null versus empty.** The engine runs on every read of a finished extraction, old ones
  included, so `discrepancies: []` means it ran and found nothing. `discrepancies` and `items`
  are `null` only when there is no result (queued, running or failed). `verification.version`
  and `verification.kinds` say which rules ran: S1 has the critical kinds only.
- **Candidate values are canonical**, in the form the write endpoints accept: money as
  `"5.70"`, dates as ISO `"2026-11-12"`, text as read. "Use this value" can send the value
  unchanged.
- **`result.fields[x].review.reasons` stays**: it is the machine's output and is never
  changed. Until S4 some reasons, such as `low_field_confidence` and
  `ocr_document_number_unchecked`, have no discrepancy. S4 maps every field review reason to
  at least one discrepancy (a warning at least) and tests that none is left without one. From
  then on the page can be driven by discrepancies alone.
- **Ids in URLs:** discrepancy ids contain `:`. The resolve route accepts them URL-encoded
  (`item%3Am4%3Aamount%3Alost_decimal`) or raw; a test covers both.
- **Pages:** `evidence[].page` and `crop.page` index the extraction's page images. There is one
  today (`page.png`), so the index is 0.

The UI should:

- show critical discrepancies first, each with the crop, the machine value, the candidates and
  their support lines;
- **never pre-fill a candidate as the value**;
- offer "use this value" (a PATCH with the candidate's value) and "keep the value" (resolve,
  with a reason);
- replace the fixed note text "probably misread (11.01?)" in `review.js`, which shows the
  example from the design document on every receipt, with the discrepancy's own candidates.

## 8. E6: regression fixture and measurement

**Fixture.** `tests/fixtures/verification/photo-7343.result.json` holds the stored result of the
synthetic receipt. It is our generator's data, not WildReceipt, so it may be committed. Unit
tests on it check that:

- the engine flags row 4 as critical (`lost_decimal`, `reread_disagrees`);
- the candidates include 5.70 with "4 of 6 reads", none marked verified;
- `machine_value` stays 370;
- the sum-consistent assignment exists, is unique and uses 29.72 for Paper towels;
- `items_unbalanced` is critical.

A database test then:

- approves, and gets 422 with `discrepancy_unresolved:item:m4:amount:lost_decimal`;
- PATCHes row m4 to 5.70, and the audit shows machine 370, old 370, new 5.70, the reviewer, the
  time and the reason;
- fixes the remaining rows, sees the discrepancies close, and approves successfully.

**Measurement** (`scripts/measure_verification.py`, dev splits only; frozen test splits are
refused by the existing harness guard). Each value of each document is compared with the gold:
header fields, and item amounts matched to gold rows as the harness does today.

| Metric | Definition |
|---|---|
| Detection precision | wrong values flagged ÷ values flagged (any severity, and critical only) |
| Detection recall | wrong values flagged ÷ wrong values |
| Critical errors missed | wrong money/required values with no critical discrepancy (the number that matters most) |
| False-positive rate | correct values flagged critical ÷ correct values |
| Accepted-wrong rate | documents that would be approvable as read (no blockers) but have a wrong value ÷ documents |
| Correction rate | flagged wrong values where some candidate equals the gold ÷ flagged wrong values; also how often the *first* candidate is the gold one (a vote-is-right rate, measured instead of assumed) |

Sets: bench-v1 dev (synthetic receipts and photos; the generator's truth), bench-real dev (CORD
and FATURA labels), bench-wild dev (WildReceipt, local only: no images or values committed,
only the counts in the ADR). Labels from a dataset are not "manually verified", so as an extra
check I inspect by hand 30 flagged values and 30 unflagged wrong values per set and report what
I find. Runs use the cached OCR where it exists, log per-document progress with an ETA to
`var/logs/`, and run in the background.

## 9. Stages

| Stage | What | Tests |
|---|---|---|
| S1 | Migration 0008; engine (critical rules, candidates, sum assignment); fixture tests | unit on the fixture and hand-made results |
| S2 | Item editing API, effective rows, recheck on rows, audit `machine_value` (**built**, 24316c0) | database tests (edit, add, remove, 409, permissions, audit) |
| S3 | Approval protection and the resolve endpoint; Garden-gloves end-to-end test (**built**, 24316c0; `scripts/demo_verification.py` drives it over HTTP) | database tests |
| S4 | E2 re-read cell and read names; warnings and informational kinds | unit; one engine test on a photo |
| S5 | Measurement on dev splits; numbers into ADR-0072 | the script's own unit tests |

Each stage: tests and ruff locally, a commit on `feat/extraction-verification`, CI, then your
go-ahead before the next stage. Nothing is merged or deployed.

## 10. Decided here, open to your veto

1. **Unreadable rows block approval** (`items_unbalanced` is critical when R-ARITH-001 cannot be
   checked because rows are unreadable and the target is confirmed). This will put more
   receipts in the "must fix" state. S5 measures how many.
2. **Auto-accepted documents** (action `accept`) are not reopened by a critical discrepancy in
   this work. The count is measured in S5. Changing the decision would be an extraction change,
   for a later ADR.
3. **The reason is optional for plain corrections** (section 6).
