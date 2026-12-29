"""Security basics (Stage 6.5, docs/SECURITY_BASICS_DESIGN.md, ADR-0043): known vulnerabilities,
the software bill of materials, licences, model files and pinned images.

    python scripts/security_check.py                 # everything (network: PyPI advisories, Trivy)
    python scripts/security_check.py --no-image      # without the container image scan
    python scripts/security_check.py --offline       # SBOM, licences, models, pins only

1. **Python vulnerabilities:** `pip-audit` on exactly the locked versions (`uv export` of uv.lock,
   with hashes): the runtime packages fail the check when a fix exists; the dev-only tools are
   reported.
2. **Image vulnerabilities:** Trivy (pinned by digest, its own container) on `documind/app:0.1.0`:
   operating-system and Python packages in the image. A HIGH or CRITICAL finding with a fixed
   version fails the check; the rest are counted.
3. **SBOM** (CycloneDX JSON, `sbom/`): `documind.cdx.json` (the runtime Python packages with
   their licences, the model files with their sha256, the pinned container images) and, from
   Trivy, `documind-image.cdx.json` (everything in the app image).
4. **Licences** against ADR-0019: allowed, allowed as an unmodified library (LGPL, MPL), forbidden
   (GPL, AGPL), or unknown (reported for a person to check, never assumed).
5. **Model files** in var/models against models.lock.json (sha256).
6. **Pins:** every image the production stack builds from or runs is pinned by digest.

Accepted findings: security/accepted.toml (a reason and an expiry date each). Report:
security/report.json. Exit 1 when anything fails.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SBOM = ROOT / "sbom"
REPORT = ROOT / "security" / "report.json"
IMAGE = "documind/app:0.1.0"
TRIVY = (
    "aquasec/trivy:0.76.1@sha256:790fd66d1697395d8693d1acaa1ea702406a20f109b6fc7bac8db623eca6c06c"
)
PINNED_FILES = ("docker/app.Dockerfile", "compose.prod.yaml")
ALLOWED = {
    "Apache-2.0", "MIT", "MIT-CMU", "MIT-0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "PSF-2.0",
    "Python-2.0", "0BSD", "Unlicense", "Zlib", "CC0-1.0", "HPND",
}  # fmt: skip
LIBRARY_ONLY = ("LGPL", "MPL-2.0")  # allowed unmodified, as a library (ADR-0019)
FORBIDDEN = ("GPL", "AGPL")
# Licence names as packages write them in their metadata, to SPDX identifiers.
NAMES = {
    "mit license": "MIT", "mit": "MIT", "apache 2.0": "Apache-2.0", "apache-2.0": "Apache-2.0",
    "apache software license": "Apache-2.0", "apache license 2.0": "Apache-2.0",
    "apache license, version 2.0": "Apache-2.0", "apache 2": "Apache-2.0",
    "bsd": "BSD-3-Clause", "bsd license": "BSD-3-Clause", "new bsd license": "BSD-3-Clause",
    "bsd-3-clause": "BSD-3-Clause", "3-clause bsd license": "BSD-3-Clause",
    "bsd 3-clause": "BSD-3-Clause", "bsd-2-clause": "BSD-2-Clause", "isc license": "ISC",
    "psf": "PSF-2.0", "python software foundation license": "PSF-2.0",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
    "gnu lesser general public license v3 (lgplv3)": "LGPL-3.0",
    "gnu library or lesser general public license (lgpl)": "LGPL", "mit-0": "MIT-0",
}  # fmt: skip
CLASSIFIER = "license :: osi approved :: "
GENERIC = {"license :: osi approved", "osi approved", "other/proprietary license"}


def run(*cmd: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=check)


def export(dev: bool) -> list[tuple[str, str]]:
    """(name, version) of the locked packages, and the requirements file with hashes."""
    flag = "--only-dev" if dev else "--no-dev"
    text = run("uv", "export", "--frozen", flag, "--no-emit-project", "--format",
               "requirements-txt").stdout  # fmt: skip
    return text, [
        (m[1].lower(), m[2]) for m in re.finditer(r"^([A-Za-z0-9_.\-]+)==([^\s;\\]+)", text, re.M)
    ]


def accepted() -> dict:
    path = ROOT / "security" / "accepted.toml"
    data = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    today = dt.date.today()
    vulns = {
        v["id"]: v
        for v in data.get("vulnerability", [])
        if dt.date.fromisoformat(v["expires"]) >= today
    }
    licences = {item["package"].lower(): item for item in data.get("licence", [])}
    return {"vulnerability": vulns, "licence": licences}


def pip_audit(requirements: str) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        req = Path(tmp) / "requirements.txt"
        req.write_text(requirements, encoding="utf-8")
        out = run(sys.executable, "-m", "pip_audit", "-r", str(req), "--require-hashes",
                  "--disable-pip", "--format", "json", "--progress-spinner", "off",
                  check=False)  # fmt: skip
    if not out.stdout.strip():
        raise RuntimeError(f"pip-audit gave no report: {out.stderr.strip()[-500:]}")
    findings = []
    for dep in json.loads(out.stdout)["dependencies"]:
        for v in dep.get("vulns", []):
            findings.append(
                {
                    "package": dep["name"],
                    "version": dep["version"],
                    "id": v["id"],
                    "aliases": v.get("aliases", []),
                    "fix_versions": v.get("fix_versions", []),
                    "summary": (v.get("description") or "")[:200],
                }
            )
    return findings


def trivy(fmt: str) -> str:
    out = run("docker", "run", "--rm", "-v", "//var/run/docker.sock:/var/run/docker.sock",
              "-v", "documind-trivy-cache:/root/.cache", TRIVY, "image", "--quiet",
              "--format", fmt, *(["--scanners", "vuln"] if fmt == "json" else []),
              IMAGE)  # fmt: skip
    return out.stdout


def image_vulns() -> list[dict]:
    report = json.loads(trivy("json"))
    findings = []
    for result in report.get("Results", []):
        for v in result.get("Vulnerabilities") or []:
            findings.append(
                {
                    "target": result.get("Target"),
                    "package": v["PkgName"],
                    "version": v.get("InstalledVersion"),
                    "id": v["VulnerabilityID"],
                    "severity": v.get("Severity", "UNKNOWN"),
                    "fixed_version": v.get("FixedVersion") or None,
                    "title": (v.get("Title") or "")[:160],
                }
            )
    return findings


def python_sbom(runtime: list[tuple[str, str]]) -> dict:
    """CycloneDX from the environment (it carries the licences), cut to the runtime packages."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "env.cdx.json"
        run(sys.executable, "-m", "cyclonedx_py", "environment", "--pyproject", "pyproject.toml",
            "--output-format", "JSON", "--output-file", str(out), sys.executable)  # fmt: skip
        bom = json.loads(out.read_text(encoding="utf-8"))
    wanted = {(n.replace("_", "-"), v) for n, v in runtime}
    bom["components"] = [
        c
        for c in bom.get("components", [])
        if (c["name"].lower().replace("_", "-"), c.get("version")) in wanted
    ]
    kept = {c["bom-ref"] for c in bom["components"]}
    bom["dependencies"] = [d for d in bom.get("dependencies", []) if d["ref"] in kept]
    for d in bom["dependencies"]:
        d["dependsOn"] = [r for r in d.get("dependsOn", []) if r in kept]
    return bom


def _spdx(text: str) -> str | None:
    """A licence as metadata writes it ("MIT", "License :: OSI Approved :: BSD License", "Apache
    Software License") as an SPDX identifier or expression; None for "OSI Approved" alone."""
    t = text.strip()
    low = t.lower()
    if low in GENERIC:
        return None
    if low.startswith(CLASSIFIER):
        low = low[len(CLASSIFIER) :]
        return NAMES.get(low, t)
    return NAMES.get(low, t)


def licence_of(component: dict) -> str | None:
    """Every licence the package's metadata states, as SPDX where known, joined by " / " (the
    sources agree in practice: a classifier and an SPDX field)."""
    found = []
    for entry in component.get("licenses", []):
        if "expression" in entry:
            found.append(entry["expression"])
        elif "license" in entry:
            lic = entry["license"]
            found.append(lic.get("id") or _spdx(lic.get("name", "")))
    return " / ".join(dict.fromkeys(f for f in found if f)) or None


def _expression_allowed(expr: str) -> bool:
    """An SPDX expression: OR needs one allowed branch, AND needs every part allowed."""
    expr = expr.strip().strip("()")
    if expr in ALLOWED:
        return True
    if " OR " in expr:
        return any(_expression_allowed(b) for b in expr.split(" OR "))
    if " AND " in expr:
        return all(_expression_allowed(b) for b in expr.split(" AND "))
    return False


def judge_licence(text: str | None) -> str:
    """allowed (an OR lets us pick the permissive option), library_only (LGPL, MPL: unmodified),
    forbidden (GPL or AGPL that no OR avoids), or unknown."""
    if not text:
        return "unknown"
    parts = [p.strip() for p in text.split(" / ")]
    if all(_expression_allowed(p) for p in parts):
        return "allowed"
    if re.search(r"(?<![L\w])A?GPL", text):
        return "forbidden"
    if any(p.startswith(LIBRARY_ONLY) for p in parts) or re.search(r"\b(LGPL|MPL)", text):
        return "library_only"
    return "unknown"


def models() -> list[dict]:
    lock = json.loads((ROOT / "models.lock.json").read_text(encoding="utf-8"))["models"]
    out = []
    for name, m in lock.items():
        path = ROOT / "var" / "models" / m["file"]
        if not path.exists():
            out.append({"model": name, "status": "absent"})
            continue
        digest = hashlib.sha256()
        with path.open("rb") as f:
            while chunk := f.read(1 << 22):
                digest.update(chunk)
        ok = digest.hexdigest() == m["sha256"]
        out.append({"model": name, "status": "ok" if ok else "MISMATCH", "file": m["file"]})
    return out


def model_components() -> list[dict]:
    lock = json.loads((ROOT / "models.lock.json").read_text(encoding="utf-8"))["models"]
    return [
        {
            "type": "machine-learning-model",
            "bom-ref": f"model:{name}",
            "name": m["file"],
            "version": m["commit"],
            "hashes": [{"alg": "SHA-256", "content": m["sha256"]}],
            "licenses": [{"license": {"id": m["license"]}}],
            "externalReferences": [
                {"type": "distribution", "url": f"https://huggingface.co/{m['repo']}"}
            ],
        }
        for name, m in lock.items()
    ]


IMAGE_REF = re.compile(r"(?:^FROM\s+|COPY\s+--from=|image:\s*)([^\s]+)", re.M)
STAGE = re.compile(r"^FROM\s+\S+\s+AS\s+(\S+)", re.M | re.I)


def image_refs(text: str) -> list[str]:
    """Every image a Dockerfile or Compose file takes from somewhere: not the ones built here,
    nor a stage of the same Dockerfile (`FROM ... AS build`, then `COPY --from=build`)."""
    stages = set(STAGE.findall(text))
    refs = IMAGE_REF.findall(text)
    return [r for r in refs if r not in stages and not r.startswith("documind/")]


def image_pins() -> list[dict]:
    out = []
    for rel in PINNED_FILES:
        for ref in image_refs((ROOT / rel).read_text(encoding="utf-8")):
            out.append({"file": rel, "image": ref, "pinned": "@sha256:" in ref})
    return out


def container_components(pins: list[dict]) -> list[dict]:
    seen, out = set(), []
    for p in pins:
        if p["image"] in seen:
            continue
        seen.add(p["image"])
        name, _, digest = p["image"].partition("@")
        out.append(
            {
                "type": "container",
                "bom-ref": f"image:{name}",
                "name": name,
                "hashes": [{"alg": "SHA-256", "content": digest.removeprefix("sha256:")}]
                if digest
                else [],
            }
        )
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="no network: no vulnerability scan")
    parser.add_argument("--no-image", action="store_true", help="skip the Trivy image scan")
    args = parser.parse_args()
    ok_list = accepted()
    SBOM.mkdir(exist_ok=True)
    report: dict = {"created": dt.datetime.now(dt.UTC).isoformat(timespec="seconds")}
    failures: list[str] = []

    runtime_req, runtime = export(dev=False)
    dev_req, dev = export(dev=True)
    report["packages"] = {"runtime": len(runtime), "dev": len(dev)}

    if not args.offline:
        python = pip_audit(runtime_req)
        dev_findings = pip_audit(dev_req)
        open_python = [
            f for f in python if f["fix_versions"] and f["id"] not in ok_list["vulnerability"]
        ]
        report["python_vulnerabilities"] = {
            "runtime": python,
            "dev_only": dev_findings,
            "failing": [f"{f['package']} {f['version']}: {f['id']}" for f in open_python],
        }
        failures += [f"python vulnerability {f['package']} {f['id']}" for f in open_python]
        if not args.no_image:
            found = image_vulns()
            failing = [
                f
                for f in found
                if f["severity"] in ("HIGH", "CRITICAL")
                and f["fixed_version"]
                and f["id"] not in ok_list["vulnerability"]
            ]
            by_severity: dict[str, dict[str, int]] = {}
            for f in found:
                s = by_severity.setdefault(f["severity"], {"total": 0, "with_fix": 0})
                s["total"] += 1
                s["with_fix"] += bool(f["fixed_version"])
            report["image_vulnerabilities"] = {
                "image": IMAGE,
                "by_severity": by_severity,
                "failing": failing,
                "high_or_critical": [f for f in found if f["severity"] in ("HIGH", "CRITICAL")],
            }
            failures += [f"image vulnerability {f['package']} {f['id']}" for f in failing]
            (SBOM / "documind-image.cdx.json").write_text(trivy("cyclonedx"), encoding="utf-8")

    bom = python_sbom(runtime)
    pins = image_pins()
    bom["components"] += model_components() + container_components(pins)
    (SBOM / "documind.cdx.json").write_text(json.dumps(bom, indent=1) + "\n", encoding="utf-8")

    licences = []
    for c in bom["components"]:
        if c["type"] != "library":
            continue
        text = licence_of(c)
        verdict = judge_licence(text)
        if c["name"].lower() in ok_list["licence"]:
            verdict = f"accepted ({ok_list['licence'][c['name'].lower()]['licence']})"
        licences.append({"package": c["name"], "version": c["version"], "licence": text,
                         "verdict": verdict})  # fmt: skip
    report["licences"] = {
        "counts": {
            v: sum(x["verdict"] == v for x in licences)
            for v in sorted({x["verdict"] for x in licences})
        },  # fmt: skip
        "not_plainly_allowed": [x for x in licences if x["verdict"] != "allowed"],
    }
    failures += [f"licence {x['package']}: {x['licence']}" for x in licences
                 if x["verdict"] in ("forbidden", "unknown")]  # fmt: skip

    report["models"] = models()
    failures += [f"model {m['model']} differs from models.lock.json" for m in report["models"]
                 if m["status"] == "MISMATCH"]  # fmt: skip
    report["image_pins"] = pins
    failures += [f"unpinned image {p['image']} in {p['file']}" for p in pins if not p["pinned"]]

    report["failures"] = failures
    REPORT.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("packages", "failures")}, indent=1))
    if "image_vulnerabilities" in report:
        print("image:", json.dumps(report["image_vulnerabilities"]["by_severity"]))
    print("licences:", json.dumps(report["licences"]["counts"]))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
