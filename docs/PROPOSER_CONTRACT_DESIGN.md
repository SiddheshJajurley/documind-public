# Design: one plug-in contract for every model (Part A)

**Status:** built (ADR-0052, 2026-11-03), with both recommendations. Differences from this
design are in the ADR: a new proposer's disagreement note is `disagrees:<name>`, and its report
is not in the JSON output until the schema's next version. Part A of
[ACCURATE_LIGHT_DESIGN.md](ACCURATE_LIGHT_DESIGN.md). It follows Part C fixes 1–4 (ADR-0047 to
ADR-0051).

## The problem today

Two models can suggest field values: the LLM (`llm/propose.py`, ADR-0032) and the trained tagger
(`models/tagger.py`, ADR-0047). Each has its own 60-line glue function in
`extraction/extract.py` (`_apply_llm`, `_apply_tagger`). The two copies do the same five jobs
slightly differently:

| Job | LLM glue | Tagger glue |
|---|---|---|
| Which fields it may fill | missing or conflict, and only "wanted" fields | missing or conflict, any field |
| Is the value on the page? | checked afterwards (`linker.ground`) | by construction (it tags page words) |
| Who turns text into a value | the LLM's own typed value (`_typed`) | the tagger's parse |
| Note and review reason | `proposed_by_llm` / `llm_value_unconfirmed` | `proposed_by_model` / `model_value_unconfirmed` |
| Settings | `llm_mode` | `tagger_path`, `tagger_mode` |

A third model, for example the Qwen vision reader, would mean a third copy. Each copy is another
place where a safety rule can be forgotten.

## The design

A model is one small adapter that answers one question: "on this page, which words are field X?"
Everything that keeps DocuMind safe happens once, in the core, for every model.

```python
# documind/proposers/base.py
class Proposer(Protocol):
    name: str                                   # "llm", "tagger", "qwen-vision"...
    def propose(self, page: Page) -> list[Proposal]: ...

@dataclass(frozen=True)
class Page:                                     # what a model may look at
    tokens: tuple[Token, ...]                   # words with boxes and OCR agreement
    lines: tuple[Line, ...]
    width: float; height: float
    image: np.ndarray | None                    # for vision models; None for text-only ones
    kind: str                                   # invoice, receipt, credit_note...
    date_order: str | None
    gaps: tuple[str, ...]                       # the fields the rules could not settle

@dataclass(frozen=True)
class Proposal:
    field: str
    text: str                                   # the answer as printed on the page
    token_ids: tuple[int, ...] = ()             # which page words, if the model knows
    score: float | None = None                  # the model's own confidence, if it has one
```

**The core (`documind/proposers/apply.py`) does the same for every proposer:**
1. **Grounding.** The proposal's words must be on the page: the words named by `token_ids`, or the
   words that the existing linker (`linker.ground`) finds for `text`. Otherwise the proposal is
   dropped and recorded as `not_on_the_page`.
2. **The same parsers.** The value is parsed from those page words by the rules' own parsers
   (amounts, dates with the receipt's date order, text). A model can never hand in a typed value.
   Today the LLM does: it returns a typed value.
3. **Mode per proposer:**
   - `fill`: fill fields that are missing or in conflict;
   - `check`: also mark a field where the model disagrees with the rules (`disagrees:<name>`),
     which means review.
4. **Never self-confirming.** A filled value is reviewed unless a rule (the arithmetic) confirms
   it. That is true today for both models, and it becomes one rule for all.
5. **Agreement recorded.** For each field, which readers gave the same value: the rules and each
   proposer. Fix 5 (Part C) uses this as a confidence feature.
6. **Order.** Proposers run in the configured order. A field filled by the first is not filled
   again by the second; in check mode the second can still disagree.

The output keeps today's `llm` and `tagger` blocks, so the API, the review screen and stored
results do not change.

**Settings:** `DOCUMIND_PROPOSERS="tagger:fill,llm:check"` or `--proposer tagger:fill` (may be
repeated). The current `--llm`, `--tagger` and `--tagger-mode` options, and the settings fields
`llm_mode`, `tagger_path` and `tagger_mode`, stay and are translated into that list, so nothing
breaks.

**Adapters:** `proposers/llm.py` and `proposers/tagger.py`, each about 30 lines. They wrap the
existing `llm/propose.py` and `models/tagger.py`; the models themselves do not change.

## How it is checked

- **Nothing changes when proposers are off** (the default): the synthetic text-layer snapshot
  (150 documents) stays byte-identical.
- **The LLM and tagger tests** (`test_llm_fill.py`, the tagger tests with the smoke model) pass
  unchanged, apart from what decision 2 changes.
- **New contract tests**, with a fake proposer:
  - a value not on the page is dropped;
  - a typed value is ignored and re-parsed from the words;
  - fill never overwrites a value the rules extracted;
  - a filled value is reviewed unless the arithmetic confirms it;
  - the order of two proposers is respected;
  - agreement is recorded.
- **bench-real dev:** not needed. Proposers are off in the benchmark config, so its numbers cannot
  move. Running it would also take about 3 hours of CPU.

## Decisions for you

1. **Review reason names:**
   - **Keep both old names** (`llm_value_unconfirmed`, `model_value_unconfirmed`), with the
     generic `model_value_unconfirmed:<name>` only for new proposers (recommended: stored
     results and the review screen keep working); or
   - **switch both to the generic form** now.
2. **LLM values re-parsed from the page words** (recommended: the safety rule "a model never hands
   in a value" then holds for every model), or keep trusting the LLM's typed value. Today's LLM
   picks among the page's own text spans, so this should change nothing measurable. A changed value
   would show up in `test_llm_fill.py`.
