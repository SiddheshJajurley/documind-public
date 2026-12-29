"""A layout-aware word tagger (LiLT, Phase 5.2, docs/PHASE5_KIT.md, ADR-0047): each OCR word gets a
tag (TOTAL, DATE, ITEM_AMOUNT...) from its text and its box. It **proposes**; the rules decide.

How it is used (`extraction.extract`, `ExtractionSettings.tagger_mode`):
- "fill": a field the rules left missing or in conflict takes the model's value. The value is
  made of words on the page (grounded by construction) and is noted `proposed_by_model`; it is a
  review reason (`model_value_unconfirmed`) unless a rule confirms it (arithmetic). So a model can
  raise recall, never accept a value nothing checks: the safety rules are unchanged.
- "check": the model also reads fields the rules found; a disagreement is a review reason
  (`model_disagrees`).

This module has two halves:
- **labels and aggregation** (pure Python, tested without torch): from per-word tags and
  probabilities to one value per field, parsed by the same normalizers as the rules;
- **the model**, in one of two runtimes with the same windows and outputs:
  - `OnnxTagger` (production, ADR-0061): `model.onnx` on ONNX Runtime, tokenized by the
    `tokenizers` library. No PyTorch: the production image has none;
  - `Tagger`: torch and transformers, imported only when such a model is loaded (training, and
    a model not yet exported).

Model directory (written by scripts/train_lilt.py, then scripts/export_onnx.py): the
transformers files, `tokenizer.json`, `documind_tagger.json` (labels, base model, training
facts) and, once exported, `model.onnx`. `load` picks ONNX whenever `model.onnx` is there.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from documind.extraction.tokens import Token
from documind.normalize.amounts import parse_amount
from documind.normalize.dates import parse_date

# Word tags. "O": not part of a field value. Field tags map to DocuMind fields; item tags are
# trained (they help the model see the table) but not used to fill fields.
LABELS = (
    "O",
    "SUPPLIER",
    "DOC_NUMBER",
    "DATE",
    "DUE_DATE",
    "SUBTOTAL",
    "TAX",
    "TOTAL",
    "ITEM_DESC",
    "ITEM_QTY",
    "ITEM_AMOUNT",
)
FIELD_OF = {
    "SUPPLIER": "supplier_name",
    "DOC_NUMBER": "document_number",
    "DATE": "date",
    "DUE_DATE": "due_date",
    "SUBTOTAL": "subtotal",
    "TAX": "tax",
    "TOTAL": "total",
}
MONEY = {"subtotal", "tax", "total"}
DATES = {"date", "due_date"}
MIN_PROBABILITY = 0.5  # a word's tag below this is treated as "O"
WINDOW_WORDS = 160  # words per model window (fits 512 subword tokens with room to spare)
META = "documind_tagger.json"
ONNX = "model.onnx"  # written by scripts/export_onnx.py
ONNX_CHECK = "model.onnx.json"  # the export's check, and the sha256 of the weights it came from


@dataclass(frozen=True)
class Proposal:
    field: str
    value: object  # Decimal, date or str, as the rules would produce
    tokens: tuple[Token, ...]
    probability: float  # the lowest word probability in the span


def normalize_box(box, width: float, height: float) -> list[int]:
    """A pixel box as LayoutLM / LiLT expect it: 0-1000 on each axis."""

    def scale(v: float, size: float) -> int:
        return max(0, min(1000, int(round(1000 * v / max(size, 1.0)))))

    return [
        scale(box.x0, width),
        scale(box.y0, height),
        scale(box.x1, width),
        scale(box.y1, height),
    ]


def aggregate(
    tokens: Sequence[Token],
    tags: Sequence[str],
    probabilities: Sequence[float],
    date_order: str | None = None,
) -> dict[str, Proposal]:
    """One proposal per field from per-word tags, or none when the tagged words do not parse:
    - amounts: the most probable tagged word that parses as an amount;
    - dates: each run of consecutive tagged words, parsed as a date (the most probable that does);
    - document number: the most probable tagged word containing a digit;
    - supplier: the run of consecutive tagged words with the highest mean probability."""
    by_field: dict[str, list[int]] = {}
    for k, (tag, p) in enumerate(zip(tags, probabilities, strict=True)):
        if tag in FIELD_OF and p >= MIN_PROBABILITY:
            by_field.setdefault(FIELD_OF[tag], []).append(k)
    out: dict[str, Proposal] = {}
    for field, idx in by_field.items():
        if field in MONEY:
            for k in sorted(idx, key=lambda k: -probabilities[k]):
                parsed = parse_amount(tokens[k].text)
                if parsed is not None:
                    out[field] = Proposal(field, parsed.value, (tokens[k],), probabilities[k])
                    break
        elif field in DATES:
            best = None
            for run in _runs(idx):
                text = " ".join(tokens[k].text for k in run)
                parsed = parse_date(text, order_hint=date_order)
                p = min(probabilities[k] for k in run)
                if (
                    parsed is not None
                    and parsed.value is not None
                    and (best is None or p > best[1])
                ):
                    best = (Proposal(field, parsed.value, tuple(tokens[k] for k in run), p), p)
            if best:
                out[field] = best[0]
        elif field == "document_number":
            for k in sorted(idx, key=lambda k: -probabilities[k]):
                if any(ch.isdigit() for ch in tokens[k].text):
                    text = tokens[k].text.strip(":#")
                    out[field] = Proposal(field, text, (tokens[k],), probabilities[k])
                    break
        else:  # supplier name
            runs = _runs(idx)
            run = max(runs, key=lambda r: sum(probabilities[k] for k in r) / len(r))
            text = " ".join(tokens[k].text for k in run).strip(" :-")
            if text:
                p = min(probabilities[k] for k in run)
                out[field] = Proposal(field, text, tuple(tokens[k] for k in run), p)
    return out


def _runs(indices: Sequence[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for k in sorted(indices):
        if runs and k == runs[-1][-1] + 1:
            runs[-1].append(k)
        else:
            runs.append([k])
    return runs


def windows(n: int, size: int = WINDOW_WORDS, overlap: int = 32) -> list[tuple[int, int]]:
    """Word windows covering 0..n, overlapping so every word has context on both sides."""
    if n <= size:
        return [(0, n)]
    out, start = [], 0
    while start < n:
        end = min(n, start + size)
        out.append((start, end))
        if end == n:
            break
        start = end - overlap
    return out


class Tagger:
    """A trained LiLT model, loaded once per directory (`load`)."""

    def __init__(self, directory: Path) -> None:
        import torch
        from transformers import AutoTokenizer, LiltForTokenClassification

        self.directory = Path(directory)
        self.meta = json.loads((self.directory / META).read_text(encoding="utf-8"))
        self.labels = tuple(self.meta["labels"])
        self.tokenizer = AutoTokenizer.from_pretrained(self.directory)
        self.model = LiltForTokenClassification.from_pretrained(self.directory).eval()
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model.to(self.device)
        self.torch = torch

    def tag(
        self, tokens: Sequence[Token], width: float, height: float
    ) -> tuple[list[str], list[float]]:
        """A tag and its probability per word (the first subword decides; windows overlap and
        the more confident window wins)."""
        tags = ["O"] * len(tokens)
        probs = [0.0] * len(tokens)
        words = [t.text for t in tokens]
        boxes = [normalize_box(t.box, width, height) for t in tokens]
        for start, end in windows(len(tokens)):
            enc = self.tokenizer(
                words[start:end],
                boxes=boxes[start:end],
                truncation=True,
                max_length=512,
                return_tensors="pt",
            )
            word_ids = enc.word_ids(0)
            with self.torch.no_grad():
                logits = self.model(
                    input_ids=enc["input_ids"].to(self.device),
                    attention_mask=enc["attention_mask"].to(self.device),
                    bbox=enc["bbox"].to(self.device),
                ).logits[0]
            soft = self.torch.softmax(logits.float(), dim=-1).cpu()
            seen = set()
            for i, w in enumerate(word_ids):
                if w is None or w in seen:
                    continue
                seen.add(w)
                p, label = soft[i].max(dim=-1)
                k = start + w
                if float(p) > probs[k]:
                    tags[k], probs[k] = self.labels[int(label)], float(p)
        return tags, probs

    def propose(
        self, tokens: Sequence[Token], width: float, height: float, date_order: str | None
    ) -> dict[str, Proposal]:
        tags, probs = self.tag(tokens, width, height)
        return aggregate(tokens, tags, probs, date_order)


class OnnxTagger:
    """The same tagger exported to ONNX (scripts/export_onnx.py): ONNX Runtime and `tokenizers`
    only. Tokenized as transformers' LayoutLMv3 tokenizer does it: words pre-split, each
    sub-word gets its word's box, the special tokens get [0, 0, 0, 0], truncated at 512."""

    MAX_TOKENS = 512

    def __init__(self, directory: Path, model_file: str = ONNX) -> None:
        import onnxruntime

        try:
            from tokenizers import Tokenizer
        except ImportError as e:
            raise RuntimeError(
                "a trained tagger needs the `tagger` extra: uv sync --extra tagger, or "
                'docker build --build-arg EXTRAS="--extra tagger" (ADR-0076)'
            ) from e

        self.directory = Path(directory)
        self.meta = json.loads((self.directory / META).read_text(encoding="utf-8"))
        self.labels = tuple(self.meta["labels"])
        self.tokenizer = Tokenizer.from_file(str(self.directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(self.MAX_TOKENS)
        self.session = onnxruntime.InferenceSession(
            str(self.directory / model_file), providers=["CPUExecutionProvider"]
        )

    def encode(self, words: Sequence[str], boxes: Sequence[list[int]]):
        """input_ids, bbox and each token's word index (None for special tokens)."""
        import numpy as np

        enc = self.tokenizer.encode(list(words), is_pretokenized=True)
        word_ids = enc.word_ids
        bbox = [boxes[w] if w is not None else [0, 0, 0, 0] for w in word_ids]
        return np.array([enc.ids], dtype=np.int64), np.array([bbox], dtype=np.int64), word_ids

    def tag(
        self, tokens: Sequence[Token], width: float, height: float
    ) -> tuple[list[str], list[float]]:
        import numpy as np

        tags = ["O"] * len(tokens)
        probs = [0.0] * len(tokens)
        words = [t.text for t in tokens]
        boxes = [normalize_box(t.box, width, height) for t in tokens]
        for start, end in windows(len(tokens)):
            ids, bbox, word_ids = self.encode(words[start:end], boxes[start:end])
            (logits,) = self.session.run(
                ["logits"], {"input_ids": ids, "attention_mask": np.ones_like(ids), "bbox": bbox}
            )
            z = logits[0] - logits[0].max(axis=-1, keepdims=True)
            soft = np.exp(z) / np.exp(z).sum(axis=-1, keepdims=True)
            seen = set()
            for i, w in enumerate(word_ids):
                if w is None or w in seen:
                    continue
                seen.add(w)
                label = int(soft[i].argmax())
                p, k = float(soft[i, label]), start + w
                if p > probs[k]:
                    tags[k], probs[k] = self.labels[label], p
        return tags, probs

    def propose(
        self, tokens: Sequence[Token], width: float, height: float, date_order: str | None
    ) -> dict[str, Proposal]:
        tags, probs = self.tag(tokens, width, height)
        return aggregate(tokens, tags, probs, date_order)


class StaleExport(RuntimeError):
    """model.onnx was exported from other weights than the model.safetensors beside it."""


def weights_sha256(directory: Path) -> str | None:
    import hashlib

    weights = Path(directory) / "model.safetensors"
    return hashlib.sha256(weights.read_bytes()).hexdigest() if weights.exists() else None


_LOAD_LOCK = threading.Lock()


def load(directory: str) -> Tagger | OnnxTagger:
    """The model in `directory`, loaded once and kept (two at most: the cross-fitting halves,
    ADR-0067). Behind a lock: pages read in parallel threads otherwise each started loading it,
    and `transformers`' lazy imports fail when that happens at once ("cannot import name
    'AutoTokenizer'", 2 of 6 receipts lost in the smoke test)."""
    with _LOAD_LOCK:
        return _load_cached(directory)


@lru_cache(maxsize=2)
def _load_cached(directory: str) -> Tagger | OnnxTagger:
    """The ONNX model when the directory has one (production), else the PyTorch one. An export
    whose recorded weights differ from the directory's weights is refused, never run."""
    path = Path(directory)
    if (path / ONNX).exists():
        check = json.loads((path / ONNX_CHECK).read_text(encoding="utf-8"))
        current = weights_sha256(path)
        if current is not None and current != check["weights_sha256"]:
            raise StaleExport(f"{path / ONNX} is from other weights: run scripts/export_onnx.py")
        return OnnxTagger(path)
    return Tagger(path)


load.cache_clear = _load_cached.cache_clear  # type: ignore[attr-defined]


def amount_equal(a: object, b: object) -> bool:
    return isinstance(a, Decimal) and isinstance(b, Decimal) and a == b
