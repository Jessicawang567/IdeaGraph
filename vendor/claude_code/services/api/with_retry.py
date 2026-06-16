"""
services/api/with_retry.py — Port of src/services/api/withRetry.ts

Wraps an async-generator API call with exponential-backoff retry logic.

Retry policy (mirrors the TypeScript implementation):
    429 (rate limit):       exponential back-off with ±25 % jitter,
                            initial 1 s, max 30 s, up to *max_retries* attempts.
    529 (API overload):     same as 429.
    Network errors
    (httpx.NetworkError,
     httpx.TimeoutException,
     anthropic.APIConnectionError):
                            up to 3 attempts, same back-off schedule.
    400, 401, 403, 404:     raise immediately — do NOT retry.
    Other 5xx:              retried up to *max_retries* times.

The caller supplies a *coroutine factory* (a zero-argument callable that
returns an async iterator / async generator).  ``with_retry`` calls that
factory fresh on every attempt so each retry opens a brand-new HTTP stream.

Usage example::

    async for event in with_retry(lambda: client.messages.stream(...)):
        process(event)
"""

from __future__ import annotations

import asyncio
import logging
import math
import random
from collections.abc import AsyncGenerator, Callable
from typing import TypeVar

import anthropic
import httpx

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Local sentinel exception
# ---------------------------------------------------------------------------


class UserAbortError(Exception):
    """Raised when ``abort_signal`` fires during a streaming API call.

    The TypeScript SDK exposes an ``APIUserAbortError`` for this; the Python
    SDK does not, so we use this small local class as the cross-module
    sentinel.  It deliberately subclasses :class:`Exception` (not
    :class:`BaseException`) so the outer ``except Exception`` handlers in the
    query loop can convert it into a ``StreamError`` event the same way they
    handle other API failures.
    """

T = TypeVar("T")

# ---------------------------------------------------------------------------
# Constants  (match the TypeScript BASE_DELAY_MS = 500 ms)
# ---------------------------------------------------------------------------

_BASE_DELAY_S: float = 0.5          # 500 ms — matches TS BASE_DELAY_MS
_MAX_DELAY_S: float = 30.0
_MAX_NETWORK_RETRIES: int = 3
_NO_RETRY_STATUSES: frozenset[int] = frozenset({400, 401, 403, 404})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _is_rate_limit_or_overload(exc: BaseException) -> bool:
    """Return True for 429 and 529 API errors."""
    if isinstance(exc, anthropic.APIStatusError):
        return exc.status_code in (429, 529)
    # Some SDK builds surface 529 as a message string inside APIError
    if isinstance(exc, anthropic.APIError):
        msg = str(exc)
        return '"type":"overloaded_error"' in msg
    return False


def _is_network_error(exc: BaseException) -> bool:
    """Return True for transient network/connection faults."""
    return isinstance(
        exc,
        (
            httpx.NetworkError,
            httpx.TimeoutException,
            anthropic.APIConnectionError,
            anthropic.APITimeoutError,
        ),
    )


def _is_no_retry_status(exc: BaseException) -> bool:
    """Return True for status codes we must never retry."""
    if isinstance(exc, anthropic.APIStatusError):
        return exc.status_code in _NO_RETRY_STATUSES
    return False


def _retry_after_seconds(exc: BaseException) -> float | None:
    """
    Extract the ``Retry-After`` header value (in seconds) if present.
    Returns None when the header is absent or unparseable.
    """
    headers: httpx.Headers | None = None
    if isinstance(exc, anthropic.APIStatusError):
        headers = exc.response.headers
    if headers is None:
        return None
    raw = headers.get("retry-after")
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _compute_delay(
    attempt: int,
    retry_after: float | None,
    initial_delay: float,
    max_delay: float,
) -> float:
    """
    Compute back-off delay for *attempt* (1-indexed).

    Honours ``Retry-After`` when present; otherwise exponential back-off
    with ±25 % jitter (mirrors getRetryDelay in withRetry.ts).
    """
    if retry_after is not None:
        return retry_after

    base = min(initial_delay * math.pow(2, attempt - 1), max_delay)
    jitter = random.random() * 0.25 * base
    return base + jitter


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def with_retry(
    factory: Callable[[], AsyncGenerator[T, None]],
    *,
    max_retries: int = 10,
    initial_delay: float = 1.0,
    max_delay: float = 30.0,
    abort_signal: asyncio.Event | None = None,
) -> AsyncGenerator[T, None]:
    """
    Wrap *factory* with exponential-backoff retry logic.

    *factory* must be a zero-argument callable that returns an async
    generator.  It is called fresh on every attempt.

    Yields
    ------
    Items produced by the async generator returned from *factory*.

    Raises
    ------
    anthropic.APIStatusError
        When retries are exhausted or the error is non-retryable.
    anthropic.APIConnectionError / httpx.NetworkError
        When the network-error retry budget is exhausted.
    Exception
        Any other unexpected exception is re-raised immediately.
    """
    # Counters are separate because network errors and rate-limit errors
    # share the same outer retry budget differently.
    network_attempts = 0
    attempt = 0

    while True:
        attempt += 1

        # Honour abort signal before opening a new stream.
        if abort_signal is not None and abort_signal.is_set():
            raise UserAbortError()

        try:
            async for item in factory():
                # Honour abort inside the streaming loop.
                if abort_signal is not None and abort_signal.is_set():
                    raise UserAbortError()
                yield item
            # Stream completed successfully — exit.
            return

        except UserAbortError:
            # Never swallow user aborts.
            raise

        except BaseException as exc:
            # ----------------------------------------------------------
            # Decide whether to retry
            # ----------------------------------------------------------

            # Hard stop: non-retryable status codes.
            if _is_no_retry_status(exc):
                raise

            is_capacity = _is_rate_limit_or_overload(exc)
            is_network = _is_network_error(exc)

            if is_network:
                network_attempts += 1
                if network_attempts > _MAX_NETWORK_RETRIES:
                    logger.error(
                        "Network error after %d attempts — giving up: %s",
                        network_attempts,
                        exc,
                    )
                    raise
            elif is_capacity:
                if attempt > max_retries:
                    logger.error(
                        "Rate-limit / overload after %d retries — giving up",
                        max_retries,
                    )
                    raise
            elif isinstance(exc, anthropic.APIStatusError) and exc.status_code >= 500:
                # Generic 5xx — retry up to max_retries.
                if attempt > max_retries:
                    raise
            else:
                # Unknown / non-retryable error.
                raise

            # ----------------------------------------------------------
            # Compute delay and wait
            # ----------------------------------------------------------
            retry_after = _retry_after_seconds(exc)
            delay = _compute_delay(
                attempt=attempt,
                retry_after=retry_after,
                initial_delay=initial_delay,
                max_delay=max_delay,
            )

            status = getattr(exc, "status_code", None)
            logger.warning(
                "API error (attempt %d, status=%s): %s — retrying in %.1fs",
                attempt,
                status,
                exc,
                delay,
            )

            # Interruptible sleep: check abort every 0.5 s.
            elapsed = 0.0
            while elapsed < delay:
                if abort_signal is not None and abort_signal.is_set():
                    raise UserAbortError()
                chunk = min(0.5, delay - elapsed)
                await asyncio.sleep(chunk)
                elapsed += chunk
