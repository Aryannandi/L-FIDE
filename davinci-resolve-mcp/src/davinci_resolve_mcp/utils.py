"""Shared helpers for Resolve MCP tools."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .errors import ResolveNotFoundError, ResolveValidationError


def ensure_non_empty(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ResolveValidationError(f"{name} must be a non-empty string", {"field": name})
    return value.strip()


def ensure_positive_int(value: int | None, name: str, allow_zero: bool = False) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise ResolveValidationError(f"{name} must be an integer", {"field": name})
    if allow_zero and value < 0:
        raise ResolveValidationError(f"{name} must be >= 0", {"field": name})
    if not allow_zero and value <= 0:
        raise ResolveValidationError(f"{name} must be > 0", {"field": name})
    return value


def normalize_media_type(media_type: str | int | None) -> int | str | None:
    """Normalize media type to Resolve constants when possible (1=video, 2=audio)."""
    if media_type is None:
        return None
    if isinstance(media_type, int):
        if media_type not in (1, 2):
            raise ResolveValidationError("media_type integer must be 1 (video) or 2 (audio)")
        return media_type
    if not isinstance(media_type, str):
        raise ResolveValidationError("media_type must be 'video', 'audio', 1, or 2")
    lowered = media_type.strip().lower()
    if lowered in {"video", "1"}:
        return 1
    if lowered in {"audio", "2"}:
        return 2
    raise ResolveValidationError("media_type must be 'video' or 'audio'", {"value": media_type})


def find_by_name(items: Iterable[Any], name: str, kind: str) -> Any:
    target = ensure_non_empty(name, f"{kind} name")
    for item in items or []:
        getter = getattr(item, "GetName", None)
        if callable(getter) and getter() == target:
            return item
    raise ResolveNotFoundError(f"{kind} not found: {target}", {"name": target, "kind": kind})


def find_timeline_by_name(project: Any, name: str) -> Any:
    target = ensure_non_empty(name, "timeline name")
    count = int(project.GetTimelineCount() or 0)
    for i in range(1, count + 1):
        timeline = project.GetTimelineByIndex(i)
        if timeline and timeline.GetName() == target:
            return timeline
    raise ResolveNotFoundError(f"Timeline not found: {target}", {"name": target})


def get_current_timeline(project: Any) -> Any:
    timeline = project.GetCurrentTimeline()
    if not timeline:
        raise ResolveNotFoundError("No current timeline is open")
    return timeline


def clip_info(clip: Any) -> dict[str, Any]:
    if clip is None:
        return {}
    info: dict[str, Any] = {}
    for attr, key in [
        ("GetName", "name"),
        ("GetClipProperty", None),
        ("GetMediaId", "media_id"),
        ("GetUniqueId", "unique_id"),
    ]:
        fn = getattr(clip, attr, None)
        if callable(fn) and key:
            try:
                info[key] = fn()
            except Exception:
                pass
    # Common clip properties; Resolve returns strings/values depending on version
    get_prop = getattr(clip, "GetClipProperty", None)
    if callable(get_prop):
        try:
            props = get_prop() or {}
            if isinstance(props, dict):
                info["properties"] = props
        except Exception:
            pass
    return info


def timeline_item_info(item: Any) -> dict[str, Any]:
    if item is None:
        return {}
    info: dict[str, Any] = {}
    for method, key in [
        ("GetName", "name"),
        ("GetDuration", "duration"),
        ("GetStart", "start"),
        ("GetEnd", "end"),
        ("GetLeftOffset", "left_offset"),
        ("GetRightOffset", "right_offset"),
    ]:
        fn = getattr(item, method, None)
        if callable(fn):
            try:
                info[key] = fn()
            except Exception:
                pass
    get_props = getattr(item, "GetProperty", None)
    if callable(get_props):
        try:
            props = get_props() or {}
            if isinstance(props, dict):
                info["properties"] = props
        except Exception:
            pass
    return info
