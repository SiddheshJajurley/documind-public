"""Learn what the supplier search needs from FATURA's **training** templates (fix 4,
docs/ACCURATE_LIGHT_DESIGN.md): page titles and the keys of contact lines.

    python scripts/build_supplier_lexicon.py    # -> src/documind/lexicon/supplier.json

FATURA annotates each invoice's parts: its TITLE ("COMMERCIAL INVOICE"), the seller's address,
email and site, the buyer's block. From the 30 training templates (never dev or test, see
scripts/make_bench_real.py), the builder keeps:
- **titles**: TITLE texts used by at least MIN_TEMPLATES templates. A title is not a supplier;
- **contact keys**: the words before ":" in contact blocks ("Address:", "Email:", "Tel:"), used
  by at least MIN_TEMPLATES templates. A line with such a key, an email, a web address or a
  street number is a contact line; the supplier's name is the line above its contact lines.
Company words ("LLC", "PLC") were tried: each training template has its own seller, so almost no
last word repeats across templates, and none is kept.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "documind" / "lexicon" / "supplier.json"
CONTACT_PARTS = ("SELLER_ADDRESS", "SELLER_EMAIL", "SELLER_SITE", "SELLER_PHONE", "BUYER",
                 "BILL_TO", "SHIP_TO")  # fmt: skip
MIN_TEMPLATES = 2
KEY = re.compile(r"\s*\(?([A-Za-z][A-Za-z ._-]{0,15}?)\s*:")


def main() -> int:
    spec = importlib.util.spec_from_file_location("mb", ROOT / "scripts" / "make_bench_real.py")
    mb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mb)
    titles: dict[str, set[int]] = defaultdict(set)
    keys: dict[str, set[int]] = defaultdict(set)
    with zipfile.ZipFile(mb.FATURA_ZIP) as z:
        for t in mb.fatura_templates()["train"]:
            for i in range(200):
                name = f"{mb.FATURA_ROOT}/Annotations/Original_Format/Template{t}_Instance{i}.json"
                try:
                    annotation = json.loads(z.read(name))
                except KeyError:
                    continue

                def text(part: str, a=annotation) -> str:
                    value = a.get(part)
                    return value.get("text", "") if isinstance(value, dict) else ""

                if title := " ".join(text("TITLE").lower().split()):
                    titles[title].add(t)
                for part in CONTACT_PARTS:
                    for line in text(part).split("\n"):
                        if m := KEY.match(line):
                            keys[" ".join(m[1].lower().split())].add(t)
    data = {
        "source": "FATURA train templates (30), annotations TITLE and contact blocks",
        "titles": sorted(k for k, v in titles.items() if len(v) >= MIN_TEMPLATES),
        "contact_keys": sorted(k for k, v in keys.items() if len(v) >= MIN_TEMPLATES),
    }
    OUT.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
