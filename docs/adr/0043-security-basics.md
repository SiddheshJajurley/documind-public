# ADR-0043: Security basics: threat model, vulnerability scans, SBOM, pinned supply chain

- **Status:** Accepted (your decision, 2026-10-29: "build 6.5 as designed with the recommended
  choices (network scans OK, Trivy for the image, backups unencrypted relying on BitLocker)")
- **Date:** 2026-10-29

## Context

Security had been built piece by piece (sandbox, text-layer check, redacted logs, accounts and
HTTPS). Nothing described the whole picture, and nothing checked the dependencies, the image or
the model files after they were chosen. Design: docs/SECURITY_BASICS_DESIGN.md.

## Decision

1. **Threat model** (`docs/THREAT_MODEL.md`): 24 threats in STRIDE terms, each with its control,
   its proof and a status: 17 handled, 6 partly handled, 1 open (backup copies, by your
   decision). To be reviewed when the deployment changes.
2. **`scripts/security_check.py`:**
   - `pip-audit` on exactly the locked Python versions;
   - Trivy 0.76.1 (pinned by digest) on the app image;
   - CycloneDX SBOMs in `sbom/`: the Python packages with their licences, the model files with
     their sha256, and the images with their digests (`documind.cdx.json`); everything in the
     image (`documind-image.cdx.json`);
   - a licence check against ADR-0019;
   - the model files checked against `models.lock.json`;
   - a check that every production image is pinned.
   It fails on a fixable runtime Python vulnerability, a fixable HIGH or CRITICAL image finding, a
   forbidden or unknown licence, a changed model file, or an unpinned image. Exceptions go in
   `security/accepted.toml`, each with a reason and an expiry date.
3. **Hardening:**
   - the Ubuntu and uv base images are pinned by digest;
   - `models.lock.json` is committed, and `fetch_models.py` rejects a file that differs from it;
   - Caddy runs as uid 1000 on a read-only root filesystem, with every capability dropped except
     NET_BIND_SERVICE, which its binary is marked with;
   - the interpreter's unused pip and ensurepip are removed from the image.
4. **Backups stay unencrypted.** The laptop's disk must be encrypted with BitLocker (your check).

## Consequences

- **First run, 2026-10-29:**
  - pip-audit: 0 known vulnerabilities in the 53 runtime and 59 development packages.
  - Licences: 46 allowed, 5 allowed as unmodified libraries (psycopg LGPL-3.0; certifi and tqdm
    MPL-2.0), 2 checked by hand and recorded (protobuf BSD-3-Clause; pypdfium2 BSD-3/Apache-2.0
    with permissive bundled libraries, FreeType under its FTL).
  - Trivy found 1 critical and 5 high vulnerabilities with fixes. All were in the interpreter's
    own pip and ensurepip, which carried old certifi, urllib3, msgpack and setuptools; the app's
    locked versions were already fixed. These were removed. **Now: 0 critical, 0 high**; 74
    medium (1 with a fix) and 11 low (3 with a fix), mostly Ubuntu packages without a fix yet.
  - **pip-audit did not see what Trivy saw:** the two scanners complement each other.
- After the image changes: `verify_prod.py` 17/17, and 466 tests pass.
- **Limits:**
  - known vulnerabilities only; a malicious package with no advisory is not caught;
  - Ubuntu's unfixed medium findings remain until Ubuntu ships fixes (rebuild the image monthly);
  - the development image `documind/app:dev` is built from the same Dockerfile, so it gets the
    same fixes at its next rebuild.
- Run the check after every dependency change and monthly (runbook).
