"""FastMCP helpers for preserving Atlassian tool error details."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from functools import wraps
from typing import Any, Generic, TypeVar

from fastmcp import FastMCP

from mcp_atlassian.utils.decorators import handle_tool_errors
from mcp_atlassian.utils.strict import strict_reads

LifespanResultT = TypeVar("LifespanResultT")


def _wrap_with_strict_reads(fn: Callable[..., Any], tags: Any) -> Callable[..., Any]:
    """Wrap *fn* to run inside strict_reads() when 'read' is in tags."""
    if "read" not in (tags or set()):
        return fn

    @wraps(fn)
    async def with_strict(*args: Any, **kw: Any) -> Any:
        with strict_reads():
            return await fn(*args, **kw)

    return with_strict


class ErrorPreservingFastMCP(FastMCP[LifespanResultT], Generic[LifespanResultT]):
    """FastMCP variant that registers tools with detailed error handling."""

    def tool(self, name_or_fn: Any = None, **kwargs: Any) -> Any:
        if inspect.isroutine(name_or_fn):
            tags = kwargs.get("tags", set())
            fn = _wrap_with_strict_reads(name_or_fn, tags)
            return super().tool(handle_tool_errors(fn), **kwargs)

        if isinstance(name_or_fn, str):
            if kwargs.get("name") is not None:
                raise TypeError(
                    "Cannot specify both a name as first argument and as keyword "
                    "argument."
                )
            kwargs = {**kwargs, "name": name_or_fn}
        elif name_or_fn is not None:
            return super().tool(name_or_fn, **kwargs)

        def decorator(fn: Callable[..., Any]) -> Any:
            tags = kwargs.get("tags", set())
            wrapped = _wrap_with_strict_reads(fn, tags)
            return super(ErrorPreservingFastMCP, self).tool(
                handle_tool_errors(wrapped), **kwargs
            )

        return decorator
