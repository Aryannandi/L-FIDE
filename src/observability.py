"""Cross-cutting tracing helpers for L-FDIE.

Every application function is decorated with :func:`log_call`, which logs:

* ``ENTER``  - function name and a safe, truncated argument summary
* ``EXIT``   - success flag, duration in milliseconds, and a safe result summary
* ``ERROR``  - exception type/message with a stack trace

Use ``LFDIE_TRACE_LEVEL`` to control verbosity (default ``DEBUG``). Use
``LFDIE_LOG_LEVEL`` in ``src.logging_config`` to control the root log level.
"""

from __future__ import annotations

import functools
import inspect
import logging
import os
import time
from collections.abc import Callable, Iterator
from typing import Any, TypeVar

# Module logger for the tracing infrastructure itself. This module is
# intentionally not decorated to avoid recursive tracing.
logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])

_TRACE_LEVEL_ENV = "LFDIE_TRACE_LEVEL"
_DEFAULT_TRACE_LEVEL = "INFO"
_MAX_REPR_CHARS = 160
_MAX_COLLECTION_ITEMS = 8
_REDACTED_KEYS = ("password", "passwd", "secret", "token", "api_key", "apikey", "authorization")


# TRACE: Get logger — tracing infrastructure helper.
def get_logger(name: str) -> logging.Logger:
    """Return the named module logger used by traced functions."""
    return logging.getLogger(name)


# TRACE: Trace level — tracing infrastructure helper.
def _trace_level() -> int:
    """Resolve the numeric log level from ``LFDIE_TRACE_LEVEL``."""
    raw = os.getenv(_TRACE_LEVEL_ENV, _DEFAULT_TRACE_LEVEL).strip().upper()
    resolved = getattr(logging, raw, None)
    if isinstance(resolved, int):
        return resolved
    logger.warning("unknown %s=%r; using %s", _TRACE_LEVEL_ENV, raw, _DEFAULT_TRACE_LEVEL)
    return getattr(logging, _DEFAULT_TRACE_LEVEL)


# TRACE: Short repr — tracing infrastructure helper.
def _short_repr(value: Any) -> str:
    """Return a bounded repr so logs never dump full files or payloads."""
    try:
        text = repr(value)
    except Exception as exc:  # pragma: no cover - defensive logging helper
        return f"<unrepresentable {type(value).__name__}: {exc}>"
    if len(text) > _MAX_REPR_CHARS:
        return text[: _MAX_REPR_CHARS - 3] + "..."
    return text


# TRACE: Safe summary — tracing infrastructure helper.
def _safe_summary(value: Any, depth: int = 0) -> Any:
    """Build a compact, non-sensitive summary of an argument or result."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return _short_repr(value)
    if isinstance(value, bytes):
        return f"<bytes len={len(value)}>"
    if isinstance(value, (list, tuple, set)):
        items = list(value)[:_MAX_COLLECTION_ITEMS]
        return {
            "type": type(value).__name__,
            "len": len(value),
            "items": [_safe_summary(item, depth + 1) for item in items],
        }
    if isinstance(value, dict):
        summary: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= _MAX_COLLECTION_ITEMS:
                summary["..."] = f"{len(value) - _MAX_COLLECTION_ITEMS} more keys"
                break
            key_text = str(key)
            if any(marker in key_text.lower() for marker in _REDACTED_KEYS):
                summary[key_text] = "<redacted>"
            else:
                summary[key_text] = _safe_summary(item, depth + 1)
        return summary
    if depth > 2:
        return f"<{type(value).__name__}>"
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            return _safe_summary(model_dump(), depth + 1)
        except Exception:
            pass
    module = getattr(value, "__module__", None)
    type_name = f"{module}.{type(value).__name__}" if module else type(value).__name__
    return f"<{type_name}>"


# TRACE: Argument summary — tracing infrastructure helper.
def _argument_summary(args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    """Summarize positional and keyword arguments for an ENTER log."""
    summary: dict[str, Any] = {}
    for index, value in enumerate(args):
        summary[f"arg{index}"] = _safe_summary(value)
    for key, value in kwargs.items():
        if any(marker in key.lower() for marker in _REDACTED_KEYS):
            summary[key] = "<redacted>"
        else:
            summary[key] = _safe_summary(value)
    return summary


# TRACE: Result summary — tracing infrastructure helper.
def _result_summary(result: Any) -> Any:
    """Summarize a return value for an EXIT log."""
    if isinstance(result, dict):
        return {
            "type": "dict",
            "keys": list(result.keys())[:_MAX_COLLECTION_ITEMS],
            "len": len(result),
        }
    return _safe_summary(result)


# TRACE: Log enter — tracing infrastructure helper.
def _log_enter(trace_logger: logging.Logger, func: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> float:
    """Log function entry and return the start time for duration measurement."""
    started = time.perf_counter()
    trace_logger.log(
        _trace_level(),
        "ENTER %s.%s args=%s",
        func.__module__,
        func.__qualname__,
        _argument_summary(args, kwargs),
    )
    return started


# TRACE: Log exit — tracing infrastructure helper.
def _log_exit(trace_logger: logging.Logger, func: Callable[..., Any], started: float, result: Any) -> None:
    """Log successful function exit, duration, and a compact result summary."""
    elapsed_ms = (time.perf_counter() - started) * 1000
    trace_logger.log(
        _trace_level(),
        "EXIT %s.%s ok duration_ms=%.2f result=%s",
        func.__module__,
        func.__qualname__,
        elapsed_ms,
        _result_summary(result),
    )


# TRACE: Log error — tracing infrastructure helper.
def _log_error(trace_logger: logging.Logger, func: Callable[..., Any], started: float, exc: BaseException) -> None:
    """Log a failed function call with duration and exception details.

    Expected 4xx HTTP errors are logged as warnings without a stack trace so
    normal validation failures do not flood the log with noise.
    """
    elapsed_ms = (time.perf_counter() - started) * 1000
    exception_name = type(exc).__name__
    status_code = getattr(exc, "status_code", None)
    is_expected_http_error = exception_name == "HTTPException" and isinstance(status_code, int) and 400 <= status_code < 500

    if is_expected_http_error:
        trace_logger.warning(
            "EXPECTED-ERROR %s.%s duration_ms=%.2f status=%s message=%s",
            func.__module__,
            func.__qualname__,
            elapsed_ms,
            status_code,
            exc,
        )
        return

    trace_logger.error(
        "ERROR %s.%s duration_ms=%.2f type=%s message=%s",
        func.__module__,
        func.__qualname__,
        elapsed_ms,
        exception_name,
        exc,
        exc_info=True,
    )


# TRACE: Log call — tracing infrastructure helper.
def log_call(trace_logger: logging.Logger | None = None) -> Callable[[F], F]:
    """Decorate a function so entry, exit, duration, and errors are logged.

    The decorator preserves the original signature via ``functools.wraps`` so
    FastAPI routes and CLI entrypoints behave exactly as before.
    """

    # TRACE: Decorate — tracing infrastructure helper.
    def decorate(func: F) -> F:
        active_logger = trace_logger or get_logger(func.__module__)

        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            # TRACE: Async wrapper — tracing infrastructure helper.
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                started = _log_enter(active_logger, func, args, kwargs)
                try:
                    result = await func(*args, **kwargs)
                except BaseException as exc:
                    _log_error(active_logger, func, started, exc)
                    raise
                _log_exit(active_logger, func, started, result)
                return result

            return async_wrapper  # type: ignore[return-value]

        if inspect.isasyncgenfunction(func):

            @functools.wraps(func)
            # TRACE: Async gen wrapper — tracing infrastructure helper.
            async def async_gen_wrapper(*args: Any, **kwargs: Any) -> Any:
                started = _log_enter(active_logger, func, args, kwargs)
                try:
                    async for item in func(*args, **kwargs):
                        yield item
                except BaseException as exc:
                    _log_error(active_logger, func, started, exc)
                    raise
                _log_exit(active_logger, func, started, "<async generator complete>")

            return async_gen_wrapper  # type: ignore[return-value]

        if inspect.isgeneratorfunction(func):

            @functools.wraps(func)
            # TRACE: Gen wrapper — tracing infrastructure helper.
            def gen_wrapper(*args: Any, **kwargs: Any) -> Iterator[Any]:
                started = _log_enter(active_logger, func, args, kwargs)
                try:
                    yield from func(*args, **kwargs)
                except BaseException as exc:
                    _log_error(active_logger, func, started, exc)
                    raise
                _log_exit(active_logger, func, started, "<generator complete>")

            return gen_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        # TRACE: Wrapper — tracing infrastructure helper.
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            # Log before execution so a crash still identifies the function.
            started = _log_enter(active_logger, func, args, kwargs)
            try:
                result = func(*args, **kwargs)
            except BaseException as exc:
                _log_error(active_logger, func, started, exc)
                raise
            _log_exit(active_logger, func, started, result)
            return result

        return wrapper  # type: ignore[return-value]

    return decorate
