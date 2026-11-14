"""Shared subprocess output consumption for text-based providers."""

import asyncio


async def drain_stderr_lines(stream: asyncio.StreamReader | None, tail: list[str]) -> None:
    """Append decoded stderr lines until EOF or task cancellation.

    Example: await drain_stderr_lines(process.stderr, stderr_lines)
    Callers retain control of the collected lines and diagnostic truncation.
    """
    assert stream is not None
    try:
        async for raw in stream:
            tail.append(raw.decode("utf-8", errors="replace").rstrip())
    except asyncio.CancelledError:
        pass
