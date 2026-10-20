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


def test_strict_reads_resets_on_exception():
    """The flag is cleared even when the body raises."""
    try:
        with strict_reads():
            raise RuntimeError("body error")
    except RuntimeError:
        pass
    # After exceptional exit, strict is off
    raise_if_strict(ValueError("should not raise"))


@pytest.mark.anyio
async def test_strict_reads_async_interleaving():
    """Two concurrent coroutines: one strict, one not; flags must not bleed."""
    import asyncio

    from mcp_atlassian.utils.strict import _STRICT_READS

    results: list[bool] = []

    async def strict_task():
        with strict_reads():
            await asyncio.sleep(0)
            results.append(_STRICT_READS.get())

    async def non_strict_task():
        await asyncio.sleep(0)
        results.append(_STRICT_READS.get())

    await asyncio.gather(strict_task(), non_strict_task())
    assert True in results   # strict task saw True
    assert False in results  # non-strict task saw False


@pytest.mark.anyio
async def test_strict_reads_reset_on_anyio_cancel():
    """Cancellation inside strict_reads() still resets the flag."""
    import anyio

    from mcp_atlassian.utils.strict import _STRICT_READS

    async def cancellable():
        with strict_reads():
            await anyio.sleep_forever()  # will be cancelled

    with anyio.CancelScope() as scope:
        scope.cancel()
        await cancellable()

    assert _STRICT_READS.get() is False, "strict flag must reset after cancellation"
