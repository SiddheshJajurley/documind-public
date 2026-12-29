"""Sprint 1, S3: the Alembic history is one straight line with one head (no database needed).

Two migrations once revised the same parent (0006 and 0007 both on 0005), which gives two heads,
and `alembic upgrade head` then refuses to run. This test fails the moment that happens again."""

from alembic.script import ScriptDirectory

from documind.storage.migrate import alembic_config

EXPECTED = ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010"]


def script() -> ScriptDirectory:
    return ScriptDirectory.from_config(alembic_config("postgresql+psycopg://x@localhost/x"))


def test_there_is_exactly_one_head() -> None:
    assert script().get_heads() == [EXPECTED[-1]]


def test_the_history_is_one_straight_line_in_order() -> None:
    revisions = list(script().walk_revisions())  # from head down to base
    assert [r.revision for r in reversed(revisions)] == EXPECTED
    for older, newer in zip(EXPECTED, EXPECTED[1:], strict=False):
        assert script().get_revision(newer).down_revision == older
