"""Deployment configuration for the API and the worker, from environment variables.

| Variable                       | Default                                                   |
|--------------------------------|-----------------------------------------------------------|
| DOCUMIND_DATABASE_URL          | postgresql+psycopg://documind:documind@127.0.0.1:55432/documind |
| DOCUMIND_BLOB_DIR              | var/blobs                                                 |
| DOCUMIND_MAX_UPLOAD_MB         | 20                                                        |
| DOCUMIND_DATE_ORDER            | (none: ambiguous dates are conflicts)                     |
| DOCUMIND_DECIMAL               | (none) "." or ","; "none": a currency with no cents (6.x)  |
| DOCUMIND_TAGGER                | (none) Phase 5: a trained tagger directory (ADR-0047)      |
| DOCUMIND_TAGGER_MODE           | off; "fill" or "check" when DOCUMIND_TAGGER is set         |
| DOCUMIND_ITEMS_OPTIONAL        | false (ADR-0025)                                          |
| DOCUMIND_OCR                   | tesseract+rapid (E25); or tesseract, rapid                |
| DOCUMIND_OCR_VOTER_WEIGHT      | 2 (E25)                                                   |
| DOCUMIND_LLM_MODE              | off; "fill" asks the small LLM when fields are missing (E06) |
| DOCUMIND_PROPOSERS             | (none) models in order, e.g. "tagger:fill,llm:check" (ADR-0052) |
| DOCUMIND_RETENTION_DAYS        | (off) documents older than this are deleted daily (4.3)   |
| DOCUMIND_API_KEY               | (none) off: required on review writes; accounts: a program's |
|                                | key, upload and read only (Stage 6.4)                      |
| DOCUMIND_AUTH                  | off (development); "accounts": every request signed in (6.4) |
|                                | exactly one of the two: anything else stops start-up      |
| DOCUMIND_ENV                   | development; "production" insists on the safe settings     |
|                                | (`AppConfig.check`, ADR-0070)                              |
| DOCUMIND_PUBLIC_ORIGIN         | the address browsers use, e.g. https://documind.localhost:8443 |
|                                | (accounts: writes from any other origin are refused)       |
| DOCUMIND_COOKIE_SECURE         | true: the session cookie is sent over HTTPS only           |
| DOCUMIND_LLM_URL               | (none) the llama.cpp server, e.g. http://llm:8080         |

The default database is the Compose service on 127.0.0.1:55432 (docs/STAGE_1_6_DESIGN.md); its
password is a local development value, not a secret. A real deployment sets the variable.

**Fail closed** (ADR-0070): a configuration is checked when it is made, in the API and the
worker alike, and a wrong one stops start-up with a message naming the variable. Before, an
unknown DOCUMIND_AUTH ("account", "Accounts") silently meant no sign-in at all. In production
(DOCUMIND_ENV=production) the checks also require accounts, an https:// public origin, Secure
cookies, a database password other than the development one, and an API key (when set) of at
least MIN_API_KEY characters. HTTPS itself is Caddy's job (compose.prod.yaml), not the app's.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from documind.extraction.settings import ExtractionSettings
from documind.fingerprint import fingerprint, fingerprint_sha256
from documind.ocr.setup import ocr_setup_id

DEFAULT_DATABASE_URL = "postgresql+psycopg://documind:documind@127.0.0.1:55432/documind"
AUTH_MODES = ("off", "accounts")
ENVIRONMENTS = ("development", "production")
MIN_API_KEY = 32  # characters; scripts/init_prod.py makes 43 (secrets.token_urlsafe(32))
DEVELOPMENT_PASSWORD = ":documind@"  # the Compose default's credentials, in any database URL


class ConfigError(ValueError):
    """A configuration DocuMind refuses to start with."""


@dataclass(frozen=True)
class AppConfig:
    database_url: str
    blob_dir: Path
    max_upload_bytes: int
    extraction: ExtractionSettings
    reread: bool = True
    api_key: str | None = None  # the review writes need it as X-API-Key when set
    retention_days: int | None = None  # Stage 4.3: delete documents older than this, daily
    auth: str = "off"  # Stage 6.4: "accounts" in production (docs/DEPLOYMENT_DESIGN.md)
    public_origin: str | None = None
    cookie_secure: bool = True
    ocr: str = field(default_factory=ocr_setup_id)
    environment: str = "development"  # "production": the safe settings are required (ADR-0070)

    def __post_init__(self) -> None:
        self.check()

    def check(self) -> None:
        """Refuse a configuration that would run with less protection than asked for."""
        if self.auth not in AUTH_MODES:
            raise ConfigError(f"DOCUMIND_AUTH must be one of {AUTH_MODES}, not {self.auth!r}")
        if self.environment not in ENVIRONMENTS:
            raise ConfigError(
                f"DOCUMIND_ENV must be one of {ENVIRONMENTS}, not {self.environment!r}"
            )
        if self.auth == "accounts" and not self.public_origin:
            raise ConfigError("DOCUMIND_AUTH=accounts needs DOCUMIND_PUBLIC_ORIGIN")
        if self.public_origin and not self.public_origin.startswith(("http://", "https://")):
            raise ConfigError("DOCUMIND_PUBLIC_ORIGIN must start with http:// or https://")
        if self.environment != "production":
            return
        problems = []
        if self.auth != "accounts":
            problems.append("DOCUMIND_AUTH must be 'accounts'")
        if not (self.public_origin or "").startswith("https://"):
            problems.append("DOCUMIND_PUBLIC_ORIGIN must be an https:// address")
        if not self.cookie_secure:
            problems.append("DOCUMIND_COOKIE_SECURE must not be false")
        if DEVELOPMENT_PASSWORD in self.database_url:
            problems.append("DOCUMIND_DATABASE_URL must not use the development password")
        if self.api_key is not None and len(self.api_key) < MIN_API_KEY:
            problems.append(f"DOCUMIND_API_KEY must have at least {MIN_API_KEY} characters")
        if problems:
            raise ConfigError("production configuration refused: " + "; ".join(problems))

    @classmethod
    def from_env(cls) -> AppConfig:
        env = os.environ
        return cls(
            database_url=env.get("DOCUMIND_DATABASE_URL", DEFAULT_DATABASE_URL),
            blob_dir=Path(env.get("DOCUMIND_BLOB_DIR", "var/blobs")),
            max_upload_bytes=int(float(env.get("DOCUMIND_MAX_UPLOAD_MB", "20")) * 1024 * 1024),
            api_key=env.get("DOCUMIND_API_KEY") or None,
            auth=env.get("DOCUMIND_AUTH", "off"),
            environment=env.get("DOCUMIND_ENV", "development"),
            public_origin=(env.get("DOCUMIND_PUBLIC_ORIGIN") or "").rstrip("/") or None,
            cookie_secure=env.get("DOCUMIND_COOKIE_SECURE", "true").lower() not in ("0", "false"),
            retention_days=int(env["DOCUMIND_RETENTION_DAYS"])
            if env.get("DOCUMIND_RETENTION_DAYS")
            else None,
            extraction=ExtractionSettings(
                date_order=env.get("DOCUMIND_DATE_ORDER") or None,
                decimal_hint=env.get("DOCUMIND_DECIMAL") or None,
                tagger_path=env.get("DOCUMIND_TAGGER") or None,
                tagger_mode=env.get("DOCUMIND_TAGGER_MODE", "off")
                if env.get("DOCUMIND_TAGGER")
                else "off",
                line_items_required=env.get("DOCUMIND_ITEMS_OPTIONAL", "").lower()
                not in ("1", "true", "yes"),
                llm_mode=env.get("DOCUMIND_LLM_MODE", "off"),
                proposers=tuple(
                    s.strip() for s in env.get("DOCUMIND_PROPOSERS", "").split(",") if s.strip()
                ),
            ),
        )

    @property
    def conninfo(self) -> str:
        """The libpq form of the URL, for psycopg and Procrastinate."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def fingerprint(self) -> dict:
        """What identifies this deployment's extraction output (ADR-0069, `documind.fingerprint`):
        settings, learned files, OCR versions and data, and the models actually in use."""
        return fingerprint(self.extraction, self.reread, self.ocr)

    @property
    def config_sha256(self) -> str:
        """The fingerprint's hash: the same file with the same fingerprint is processed once
        (docs/STAGE_1_6_DESIGN.md, idempotency). Computing it may ask the LLM server which model
        it serves; call `fingerprint()` once and hash that when both are needed."""
        return fingerprint_sha256(self.fingerprint())


def settings_sha256(settings: ExtractionSettings, reread: bool, ocr: str) -> str:
    """The extraction fingerprint's hash for these settings (ADR-0069)."""
    return fingerprint_sha256(fingerprint(settings, reread, ocr))
