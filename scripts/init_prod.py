"""Create var/prod.env for the production stack (Stage 6.4, docs/DEPLOYMENT_DESIGN.md): a random
database password, a random API key for programs, and the laptop's time offset for the backup
schedule. Never overwrites an existing file (that would lock the database out). var/ is never
committed. `python -m documind start` does this too, and starts the stack (ADR-0077).

    python scripts/init_prod.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from documind.launch import ENV_FILE, create_env

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    if not create_env(ROOT):
        print(f"{ENV_FILE} exists: not overwritten", file=sys.stderr)
        return 1
    print(f"wrote {ENV_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
