"""Tests for mcp_atlassian.utils.strict (D16)."""

import pytest

from mcp_atlassian.utils.strict import raise_if_strict, strict_reads


def test_raise_if_strict_only_inside_context():
    """raise_if_strict is a no-op outside the context but re-raises inside it."""
    exc = ValueError("boom")

    # Outside: no exception raised
    raise_if_strict(exc)

    # Inside: the same object is raised
    with pytest.raises(ValueError, match="boom"):
        with strict_reads():
            raise_if_strict(exc)


def test_raise_if_strict_noop_after_context():
    """The flag is cleared when the context exits."""
    with strict_reads():
        pass
    raise_if_strict(RuntimeError("should not raise"))


def test_strict_reads_nested():
    """Nested strict_reads() contexts don't interfere."""
    with strict_reads():
        with strict_reads():
            exc = ValueError("inner")
            with pytest.raises(ValueError):
                raise_if_strict(exc)
        # Still strict in outer context
        with pytest.raises(ValueError):
            raise_if_strict(ValueError("outer"))
    # Not strict outside
    raise_if_strict(ValueError("after"))
