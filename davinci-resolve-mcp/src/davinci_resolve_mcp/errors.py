"""Error types and safe tool result helpers for the Resolve MCP server."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class ResolveMCPError(Exception):
    """Structured error that can be returned to MCP clients."""

    message: str
    code: str = "resolve_error"
    details: dict[str, Any] | None = None

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.message

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": False,
            "error": {
                "code": self.code,
                "message": self.message,
            },
        }
        if self.details:
            payload["error"]["details"] = self.details
        return payload


class ResolveConnectionError(ResolveMCPError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message=message, code="resolve_connection_error", details=details)


class ResolveNotFoundError(ResolveMCPError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message=message, code="not_found", details=details)


class ResolveValidationError(ResolveMCPError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message=message, code="validation_error", details=details)


class ResolveOperationError(ResolveMCPError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message=message, code="operation_failed", details=details)


def ok(data: Any = None, **extra: Any) -> dict[str, Any]:
    """Return a standard success payload."""
    payload: dict[str, Any] = {"ok": True}
    if data is not None:
        payload["data"] = data
    payload.update(extra)
    return payload


def err(error: Exception | str, code: str = "error", details: dict[str, Any] | None = None) -> dict[str, Any]:
    """Convert an exception/string to a standard error payload."""
    if isinstance(error, ResolveMCPError):
        return error.to_dict()
    message = str(error) if not isinstance(error, str) else error
    payload: dict[str, Any] = {"ok": False, "error": {"code": code, "message": message}}
    if details:
        payload["error"]["details"] = details
    return payload
