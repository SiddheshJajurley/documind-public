"""Phase 5.2 (E08): fine-tune LiLT to tag words (docs/PHASE5_KIT.md, ADR-0047).

    python scripts/train_lilt.py                     # var/training -> var/models/lilt-documind
    python scripts/train_lilt.py --smoke             # CPU plumbing test: tiny model, 2 steps

The base model is SCUT-DLVCLab/lilt-roberta-en-base (MIT), pinned to a revision. Words are split
into windows of up to WINDOW_WORDS words (the same windows the tagger uses); a word's tag goes on
its first sub-word, the others are ignored in the loss. AdamW with linear warm-up and decay,
mixed precision on CUDA (bf16 when supported, else fp16). After every epoch: word-level precision
/ recall / F1 per tag on var/training/val.jsonl; the best macro F1 (over field tags) is kept.

Written next to the model: documind_tagger.json (labels, base, revision, the data's sha256, epoch
metrics, peak GPU memory, seconds). Then evaluate it on bench-real dev with the harness:

    python -m documind eval run --manifest eval/manifests/bench-real-dev.jsonl \\
        --out eval/baselines/bench-real-dev-lilt --date-order DMY \\
        --tagger var/models/lilt-documind --tagger-mode fill
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from documind.models.tagger import LABELS, META, WINDOW_WORDS, windows  # noqa: E402

BASE = "SCUT-DLVCLab/lilt-roberta-en-base"
REVISION = "96328faae824978e47bd0e8ea09f66b85efda5f5"
FIELD_TAGS = [t for t in LABELS if t != "O"]


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def examples(rows: list[dict], tokenizer, label_id: dict) -> list[dict]:
    """The LiLT tokenizer (LayoutLMv3's) takes words with their boxes and tags: it splits words
    into sub-words, repeats each word's box, and puts the tag on the first sub-word only."""
    out = []
    for r in rows:
        for start, end in windows(len(r["words"])):
            enc = tokenizer(
                r["words"][start:end],
                boxes=r["boxes"][start:end],
                word_labels=[label_id[t] for t in r["tags"][start:end]],
                truncation=True,
                max_length=512,
            )
            out.append(
                {"input_ids": enc["input_ids"], "bbox": enc["bbox"], "labels": enc["labels"]}
            )
    return out


def batches(items: list[dict], size: int, pad_id: int, shuffle: bool, rng: random.Random):
    import torch

    order = list(range(len(items)))
    if shuffle:
        rng.shuffle(order)
    for i in range(0, len(order), size):
        chunk = [items[k] for k in order[i : i + size]]
        n = max(len(c["input_ids"]) for c in chunk)

        def pad(key, value, c, n=n):
            return c[key] + [value] * (n - len(c[key]))

        yield {
            "input_ids": torch.tensor([pad("input_ids", pad_id, c) for c in chunk]),
            "attention_mask": torch.tensor(
                [[1] * len(c["input_ids"]) + [0] * (n - len(c["input_ids"])) for c in chunk]
            ),  # noqa: E501
            "bbox": torch.tensor([pad("bbox", [0, 0, 0, 0], c) for c in chunk]),
            "labels": torch.tensor([pad("labels", -100, c) for c in chunk]),
        }


def evaluate(model, items, device, pad_id) -> dict:
    """Word-level precision / recall / F1 per field tag (the first sub-word's prediction)."""
    import torch

    tp, fp, fn = ({t: 0 for t in FIELD_TAGS} for _ in range(3))
    model.eval()
    with torch.no_grad():
        for b in batches(items, 8, pad_id, False, random.Random(0)):
            b = {k: v.to(device) for k, v in b.items()}
            pred = model(input_ids=b["input_ids"], attention_mask=b["attention_mask"],
                         bbox=b["bbox"]).logits.argmax(-1)  # fmt: skip
            mask = b["labels"] != -100
            for gold, got in zip(b["labels"][mask].tolist(), pred[mask].tolist(), strict=True):
                g, p = LABELS[gold], LABELS[got]
                if g == p and g != "O":
                    tp[g] += 1
                else:
                    if p != "O":
                        fp[p] += 1
                    if g != "O":
                        fn[g] += 1
    model.train()
    per = {}
    for t in FIELD_TAGS:
        prec = tp[t] / (tp[t] + fp[t]) if tp[t] + fp[t] else 0.0
        rec = tp[t] / (tp[t] + fn[t]) if tp[t] + fn[t] else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        per[t] = {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4),
                  "support": tp[t] + fn[t]}  # fmt: skip
    present = [v["f1"] for v in per.values() if v["support"]]
    return {"macro_f1": round(sum(present) / len(present), 4) if present else 0.0, "per_tag": per}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "var" / "training")
    parser.add_argument("--out", type=Path, default=ROOT / "var" / "models" / "lilt-documind")
    parser.add_argument("--epochs", type=int, default=12)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--lr", type=float, default=5e-5)
    parser.add_argument("--seed", type=int, default=20261030)
    parser.add_argument("--smoke", action="store_true", help="tiny random model, 2 steps, CPU")
    args = parser.parse_args()

    import torch
    from transformers import AutoTokenizer, LiltConfig, LiltForTokenClassification

    if args.smoke:
        args.data = ROOT / "var" / "training-smoke"
        args.out = ROOT / "var" / "models" / "lilt-smoke"
        args.epochs = 1
    rng = random.Random(args.seed)
    torch.manual_seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    label_id = {t: k for k, t in enumerate(LABELS)}
    id2label = dict(enumerate(LABELS))
    tokenizer = AutoTokenizer.from_pretrained(BASE, revision=REVISION)
    if args.smoke:  # a tiny untrained model: tests the code, not the learning
        config = LiltConfig(
            vocab_size=len(tokenizer),
            hidden_size=48,  # LiLT splits its layout channel 6 ways: 48 / 4 / 6 = 2
            num_hidden_layers=1,
            num_attention_heads=2,
            intermediate_size=64,
            num_labels=len(LABELS),
            id2label=id2label,
            label2id=label_id,
        )
        model = LiltForTokenClassification(config)
    else:
        model = LiltForTokenClassification.from_pretrained(
            BASE, revision=REVISION, num_labels=len(LABELS), id2label=id2label, label2id=label_id
        )
    model.to(device)

    train_rows, val_rows = read(args.data / "train.jsonl"), read(args.data / "val.jsonl")
    train = examples(train_rows, tokenizer, label_id)
    val = examples(val_rows, tokenizer, label_id)
    steps_per_epoch = math.ceil(len(train) / args.batch_size)
    total_steps = 2 if args.smoke else steps_per_epoch * args.epochs
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    warmup = max(1, total_steps // 10)

    def schedule(s: int) -> float:  # linear warm-up, then linear decay to 0
        return min(1.0, (s + 1) / warmup) * max(
            0.0, (total_steps - s) / max(1, total_steps - warmup)
        )

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, schedule)
    use_amp = device == "cuda"
    dtype = torch.bfloat16 if use_amp and torch.cuda.is_bf16_supported() else torch.float16
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp and dtype == torch.float16)
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    print(f"{device}: {len(train)} train windows, {len(val)} val; {total_steps} steps", flush=True)

    history, best, step, started = [], -1.0, 0, time.perf_counter()
    for epoch in range(1, args.epochs + 1):
        for b in batches(train, args.batch_size, tokenizer.pad_token_id, True, rng):
            b = {k: v.to(device) for k, v in b.items()}
            with torch.autocast(device_type="cuda", dtype=dtype, enabled=use_amp):
                loss = model(**b).loss
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            optimizer.zero_grad(set_to_none=True)
            scheduler.step()
            step += 1
            if step % 50 == 0:
                print(f"  step {step}/{total_steps} loss {loss.item():.4f}", flush=True)
            if step >= total_steps:
                break
        metrics = evaluate(model, val, device, tokenizer.pad_token_id)
        metrics |= {"epoch": epoch, "step": step, "loss": round(loss.item(), 4)}
        history.append(metrics)
        print(f"epoch {epoch}: val macro F1 {metrics['macro_f1']}", flush=True)
        if metrics["macro_f1"] > best or args.smoke:
            best = metrics["macro_f1"]
            args.out.mkdir(parents=True, exist_ok=True)
            model.save_pretrained(args.out)
            tokenizer.save_pretrained(args.out)
            # An ONNX export of earlier weights is now stale (ADR-0061): export again.
            for stale in ("model.onnx", "model.int8.onnx", "model.onnx.json"):
                (args.out / stale).unlink(missing_ok=True)
        if step >= total_steps:
            break

    data_sha = hashlib.sha256(
        (args.data / "train.jsonl").read_bytes() + (args.data / "val.jsonl").read_bytes()
    ).hexdigest()
    meta = {
        "labels": list(LABELS),
        "base": BASE,
        "revision": REVISION,
        "smoke": args.smoke,
        "data_sha256": data_sha,
        "train_documents": len(train_rows),
        "val_documents": len(val_rows),
        "window_words": WINDOW_WORDS,
        "best_val_macro_f1": best,
        "history": history,
        "device": torch.cuda.get_device_name(0) if device == "cuda" else "cpu",
        "peak_gpu_memory_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2)
        if device == "cuda"
        else None,
        "seconds": round(time.perf_counter() - started, 1),
        "settings": {k: str(v) for k, v in vars(args).items()},
    }
    (args.out / META).write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(json.dumps({k: meta[k] for k in ("best_val_macro_f1", "peak_gpu_memory_gb", "seconds")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
