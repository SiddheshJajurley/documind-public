"""Edit distance and character alignment (Levenshtein, 1966).

The edit distance between two strings is the fewest single-character insertions, deletions
and substitutions that turn one into the other: "1,476.0O" -> "1,476.00" is 1 substitution.
The alignment is the list of those operations, which character voting needs.
"""

from __future__ import annotations


def _table(a: str, b: str) -> list[list[int]]:
    """dp[i][j] = edit distance between a[:i] and b[:j]."""
    dp = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        dp[i][0] = i
    for j in range(len(b) + 1):
        dp[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            dp[i][j] = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost)
    return dp


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    return _table(a, b)[len(a)][len(b)]


def normalized_edit_distance(a: str, b: str) -> float:
    """0 for identical strings, 1 for completely different ones."""
    longest = max(len(a), len(b))
    return levenshtein(a, b) / longest if longest else 0.0


def align(a: str, b: str) -> list[tuple[str | None, str | None]]:
    """A minimum-cost alignment as (char of a, char of b) pairs.

    (x, x) is a match, (x, y) a substitution, (x, None) a deletion from a, and
    (None, y) an insertion of y. Ties prefer match/substitution, then deletion, so the
    result is deterministic.
    """
    dp = _table(a, b)
    i, j = len(a), len(b)
    ops: list[tuple[str | None, str | None]] = []
    while i > 0 or j > 0:
        if i > 0 and j > 0 and dp[i][j] == dp[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            ops.append((a[i - 1], b[j - 1]))
            i, j = i - 1, j - 1
        elif i > 0 and dp[i][j] == dp[i - 1][j] + 1:
            ops.append((a[i - 1], None))
            i -= 1
        else:
            ops.append((None, b[j - 1]))
            j -= 1
    ops.reverse()
    return ops
