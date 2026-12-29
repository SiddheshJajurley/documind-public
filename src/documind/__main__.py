"""`python -m documind ...`: see documind.cli."""

from documind.cli import main

# Guarded: the parser sandbox starts its child with "spawn", which imports this module again.
if __name__ == "__main__":
    raise SystemExit(main())
