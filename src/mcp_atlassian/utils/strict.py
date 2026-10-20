"""Opt-in strict read mode: failed backend calls raise instead of returning empty."""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

_STRICT_READS: ContextVar[bool] = ContextVar("_STRICT_READS", default=False)


@contextmanager
def strict_reads() -> Generator[None, None, None]:
    """Enable strict error propagation for the duration of the block.

    Inside this context, read-tool mixin sites that normally swallow exceptions
    and return [] will instead re-raise, causing handle_tool_errors to produce
    isError=true with the real reason.
    """
    token = _STRICT_READS.set(True)
    try:
        yield
    finally:
        _STRICT_READS.reset(token)


def raise_if_strict(exc: BaseException) -> None:
    """Re-raise *exc* when inside a strict_reads() context, else return silently."""
    if _STRICT_READS.get():
        raise exc
