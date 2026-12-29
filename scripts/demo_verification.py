"""End-to-end demo of the verification workflow (ADR-0072) over real HTTP: upload a receipt photo,
show the discrepancies, try to approve, type the printed values, keep a doubted value with a reason,
approve, print the audit trail. Run against a development API and worker (never production):

    python scripts/demo_verification.py PHOTO [BASE_URL]   # default http://127.0.0.1:8099

The values typed are the ones the sum assignment lists; in this demo a person (the script) chooses
to send them, after checking them against the paper. Nothing in the API applies a candidate."""

import sys
import time
from urllib.parse import quote

import httpx

BASE = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8099"
photo = sys.argv[1]
c = httpx.Client(base_url=BASE, timeout=60)


def show(title, value=""):
    print(f"\n== {title}\n{value}" if value != "" else f"\n== {title}")


up = c.post("/v1/documents", files={"file": ("photo-7343.jpg", open(photo, "rb"), "image/jpeg")})
print("upload:", up.status_code, up.json().get("id"))
eid = up.json()["id"]
for _ in range(240):
    body = c.get(f"/v1/extractions/{eid}").json()
    if body["status"] in ("succeeded", "failed"):
        break
    time.sleep(2)
print("status:", body["status"], "action:", body["action"], "version:", body["version"])
if body["status"] != "succeeded":
    sys.exit(1)

review = body["review"]
show("counts", review["counts"])
show("blockers", "\n".join(review["blockers"]))
show("critical discrepancies")
for d in review["discrepancies"]:
    if d["severity"] != "critical":
        continue
    cands = "; ".join(
        f"{x['value']} [{', '.join(s['source'] for s in x['supports'])}]" for x in d["candidates"]
    )
    print(
        f"- {d['id']}: {d['message']}\n    value={d['value']} machine={d['machine_value']}"
        f" candidates: {cands or '-'}"
    )
    if "sum_search" in d:
        print("    sum_search:", d["sum_search"])

gloves = next(
    (i for i in body["result"]["line_items"] if "glove" in i["description"].lower()), None
)
show(
    "Garden gloves in the machine result",
    gloves and {k: gloves[k] for k in ("line", "amount", "notes")},
)

failed = sorted({x["rule"] for x in review["checks"] if x["outcome"] == "fail"})
legacy = c.post(
    f"/v1/extractions/{eid}/approve",
    json={
        "expected_version": body["version"],
        "reviewer": "demo",
        "overrides": failed,
        "note": "try to override every failed rule",
    },
)
show("approve with every rule overridden", f"{legacy.status_code} {legacy.json().get('detail')}")

stale = c.patch(
    f"/v1/extractions/{eid}/items/m4",
    json={
        "expected_version": body["version"] - 1 if body["version"] > 1 else 99,
        "reviewer": "demo",
        "amount": "5.70",
    },
)
show("edit with a stale version", f"{stale.status_code} {stale.json().get('code')}")

# The reviewer reads the paper receipt and types the printed values. Here they are the values
# the engine's unique sum assignment lists; a person chooses to send them.
version = body["version"]
unbalanced = next((d for d in review["discrepancies"] if d["code"] == "items_unbalanced"), None)
typed = {
    a["row"]: a["value"] for a in (unbalanced or {}).get("sum_search", {}).get("assignment", [])
}
for row, value in typed.items():
    r = c.patch(
        f"/v1/extractions/{eid}/items/{row}",
        json={
            "expected_version": version,
            "reviewer": "demo",
            "amount": value,
            "note": "typed from the paper receipt",
        },
    )
    print(f"PATCH items/{row} amount={value}: {r.status_code}")
    r.raise_for_status()
    version = r.json()["version"]
body = c.get(f"/v1/extractions/{eid}").json()
for d in body["review"]["discrepancies"]:
    if d["severity"] == "critical" and d["status"] == "open" and d["target"]["kind"] == "field":
        # The paper receipt prints 11/12/2026, day first: the machine's date is what is printed.
        # A person keeps it with a reason; the candidate (the other order) would be wrong.
        r = c.post(
            f"/v1/extractions/{eid}/discrepancies/{quote(d['id'], safe='')}/resolve",
            json={
                "expected_version": version,
                "reviewer": "demo",
                "resolution": "value_is_correct",
                "note": "checked on paper",
            },
        )
        print(f"resolve {d['id']}: {r.status_code}")
        version = r.json()["version"]

body = c.get(f"/v1/extractions/{eid}").json()
show(
    "after the review", f"counts={body['review']['counts']}\nblockers={body['review']['blockers']}"
)
m4 = next((r for r in body["review"]["items"] if r["row"] == "m4"), None)
show(
    "row m4 effective vs machine",
    m4
    and {
        "amount": m4["amount"],
        "machine": m4["machine"]["amount"],
        "reviewed": m4["reviewed"].get("amount"),
    },
)
blockers = body["review"]["blockers"]
overrides = sorted({b.split(":", 1)[1] for b in blockers if b.startswith("rule_failed:")})
ok = c.post(
    f"/v1/extractions/{eid}/approve",
    json={
        "expected_version": version,
        "reviewer": "demo",
        "overrides": overrides,
        "note": "remaining rule failures accepted" if overrides else None,
    },
)
show("approve", f"{ok.status_code} {ok.json().get('review_status') or ok.json().get('detail')}")
show("audit trail")
for e in c.get(f"/v1/extractions/{eid}/events").json()["events"]:
    print(
        f"v{e['version']} {e['action']:<20} {str(e['field']):<34} machine={e['machine_value']}"
        f" old={e['old_value']} new={e['new_value']} by={e['reviewer']} note={e['note']}"
    )
