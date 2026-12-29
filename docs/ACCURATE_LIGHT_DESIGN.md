# Design: accurate, light, easy to plug a model into (no fine-tuning for now)

**Status:** design, awaiting your go-ahead (2026-11-02). Your direction: "no fine-tuning for now …
one model-plug-in contract, ONNX on CPU (no PyTorch in production), and the CPU accuracy fixes
ranked by the research." Starting point: bench-real dev micro F1 0.810, 0 accepted wrong, 0
accepted at all (ADR-0046). Research: docs/RESEARCH_IMPROVEMENTS_2026-11.md.

## Part A: one contract for every model

Today two "proposers" exist: the LLM (ADR-0032) and the tagger (ADR-0047). Each has its own glue
in `extraction/extract.py`. One small contract replaces both, so a future model is one adapter
file.

```python
class Proposer(Protocol):          # documind/proposers/base.py
    name: str                       # "llm", "tagger", "qwen-vision"...
    def propose(self, page: Page) -> list[Proposal]: ...

@dataclass(frozen=True)
class Page:                         # what a model may look at
    tokens: tuple[Token, ...]       # OCR or text-layer words with boxes and agreement
    width: float; height: float
    image: np.ndarray | None        # for visual models; None for text-only ones
    kind: str                       # invoice, receipt, credit_note...
    date_order: str | None; decimal_hint: str | None

@dataclass(frozen=True)
class Proposal:
    field: str; text: str           # the model's answer as printed text
    token_ids: tuple[str, ...]      # which page words it points at (may be empty)
    score: float | None             # the model's own confidence, if it has one
```

**The core, not the model, enforces safety:**
1. **Grounding.** The proposed text must match page words: the given ones, or ones found by the
   E05 linker. Otherwise it is dropped (`not_on_the_page`).
2. **The same parsers.** The value is re-parsed from those words with the rules' normalizers (the
   locale included). A model can never hand in a typed value.
3. **Modes per proposer:** `fill` (only missing or conflicting fields) or `check` (disagreement
   means review).
4. **Never self-confirming.** A proposed value is reviewed unless a rule confirms it. One generic
   reason replaces two: `model_value_unconfirmed:<name>`.
5. **Agreement is recorded.** For each field: which readers (rules, each proposer) gave the same
   value. That feeds calibration (Part C, fix 2).

Configured as a list, in order: `DOCUMIND_PROPOSERS="tagger:fill,llm:fill"`; the CLI takes
`--proposer tagger:fill`. The current `llm_mode` and `tagger_*` settings become aliases, so nothing
breaks.

## Part B: ONNX on CPU, no PyTorch in production

- **Export once, on any machine with the `train` extra:** `scripts/export_onnx.py MODEL_DIR` writes
  `model.onnx` plus the tokenizer's `tokenizer.json`. Optionally also an int8-quantized copy
  (`onnxruntime.quantization.quantize_dynamic`), measured before it is trusted.
- **Run with what production already has:** ONNX Runtime (already a dependency, for RapidOCR) and
  `tokenizers` (Hugging Face's tokenizer library, Apache-2.0, about 10 MB, no PyTorch). The tagger
  adapter loads `model.onnx` when present and needs no PyTorch.
- **Checks:**
  - outputs within 1e-3 of PyTorch on 20 pages;
  - ms per page, fp32 vs int8;
  - field agreement of int8 vs fp32 on bench-real dev.
- **Honest limit:** without fine-tuning there is no trained tagger to ship yet. Part B makes any
  future model (trained by us later, or a permissive pretrained one) a file drop: copy the folder,
  set `DOCUMIND_PROPOSERS`. It is tested with the smoke model, for plumbing only.

## Part C: CPU accuracy fixes, ranked (research shortlist, adapted)

Each is tuned on bench-real **dev** only, re-measured on dev with 0 accepted wrong required. The
order is by what each unlocks.

| Order | Fix | Unlocks (dev) | How |
|---|---|---|---|
| 1 | **Cut-off judged by content, not paper** | 85 CORD photos sent to retake | A side is cut only when OCR *text* touches that frame edge. Paper touching the edge with a margin of text inside is fine. Measured on hand-checked dev photos: never let a truly cut receipt through |
| 2 | **Locale candidates → arithmetic → review** | Amount misreads (17 wrong CORD totals) | Every interpretation of an amount; keep it only if exactly one fits the currency's decimals and the arithmetic. Otherwise review |
| 3 | **Labels mined from training data** | Unknown labels (PB1, service charge, Indonesian), CORD routed `unknown` | CORD *train* key words (`is_key`) and FATURA *train* templates, never dev/test. Service charge becomes a component of the total in R-ARITH-002 |
| 4 | **Supplier: rank the top text** | Supplier 17/40 | Skip logo or banner lines without letters-and-spaces names; prefer legal suffixes (Ltd, Inc, PT, CV), address or tax-ID neighbours |
| 5 | **Agreement and grounding features** | AUROC 0.785 | Tesseract vs RapidOCR agreement per value, rule vs proposer agreement (Part A), value-region sharpness |
| 6 | **Per-domain calibration, document-level** | 3.7% wrong kept at 0.925 | Domains: invoice / receipt × locale. Fit and check the threshold on separate document folds (VerifyDoc); the 0.5% target per domain; a domain without enough data stays "review" |

Not now: the Qwen3.5-2B vision reader (needs its `mmproj` file and a CPU speed test), UVDoc
dewarping, OCR digit fine-tuning. Each is a candidate later proposer through Part A.

## Order of work

1. **Part C fixes 1–4**: cheap, each measured on dev, each its own commit.
2. **Part A**: the LLM and tagger moved onto the contract, with outputs identical before and after
   on the synthetic regression set.
3. **Part B**: ONNX export and the runtime adapter, checked against PyTorch with the smoke model.
4. **Part C fixes 5–6**: they use Part A's agreement signal.
5. The bench-real **test** split stays frozen until you decide to make the final comparison, once.

## Decisions for you

1. **The order above** (recommended: fixes 1–4 first, because they move the numbers), or the
   contract and ONNX first.
2. **Service charge in the arithmetic:** total = subtotal + service + tax when a service line is
   printed (recommended), or keep such receipts in review.
