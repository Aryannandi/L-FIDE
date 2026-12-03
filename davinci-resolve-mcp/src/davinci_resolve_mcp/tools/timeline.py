"""Timeline and editing tools."""

from __future__ import annotations

from typing import Any

from ..errors import ResolveNotFoundError, ResolveOperationError, ResolveValidationError, err, ok
from ..resolve_client import ResolveClient
from ..utils import (
    clip_info,
    ensure_non_empty,
    ensure_positive_int,
    find_by_name,
    find_timeline_by_name,
    get_current_timeline,
    normalize_media_type,
    timeline_item_info,
)


def _get_timeline(project: Any, timeline_name: str | None) -> Any:
    if timeline_name:
        return find_timeline_by_name(project, timeline_name)
    return get_current_timeline(project)


def _find_clip_in_folder(folder: Any, clip_name: str) -> Any | None:
    for clip in folder.GetClipList() or []:
        if clip.GetName() == clip_name:
            return clip
    for sub in folder.GetSubFolderList() or []:
        found = _find_clip_in_folder(sub, clip_name)
        if found:
            return found
    return None


def _resolve_media_pool_item(media_pool: Any, clip_name: str) -> Any:
    root = media_pool.GetRootFolder()
    clip = _find_clip_in_folder(root, ensure_non_empty(clip_name, "clip_name"))
    if not clip:
        raise ResolveNotFoundError(f"Media pool clip not found: {clip_name}", {"clip_name": clip_name})
    return clip


def _get_timeline_item(timeline: Any, track_type: str, track_index: int, item_index: int) -> Any:
    track_type = ensure_non_empty(track_type, "track_type").lower()
    if track_type not in {"video", "audio", "subtitle"}:
        raise ResolveValidationError("track_type must be video, audio, or subtitle")
    ensure_positive_int(track_index, "track_index")
    ensure_positive_int(item_index, "item_index")
    items = timeline.GetItemListInTrack(track_type, track_index) or []
    if item_index < 1 or item_index > len(items):
        raise ResolveNotFoundError(
            f"Timeline item index {item_index} out of range for {track_type} track {track_index}",
            {"track_type": track_type, "track_index": track_index, "item_index": item_index, "count": len(items)},
        )
    return items[item_index - 1]


def register_timeline_tools(server: Any, client: ResolveClient) -> None:
    @server.tool(description="List timelines in the current project.")
    def resolve_list_timelines() -> dict[str, Any]:
        try:
            project = client.get_current_project()
            count = int(project.GetTimelineCount() or 0)
            timelines = []
            for i in range(1, count + 1):
                tl = project.GetTimelineByIndex(i)
                if tl:
                    timelines.append({"index": i, "name": tl.GetName()})
            current = project.GetCurrentTimeline()
            return ok({"count": count, "timelines": timelines, "current": current.GetName() if current else None})
        except Exception as e:
            return err(e)

    @server.tool(description="Create a new empty timeline in the current project.")
    def resolve_create_timeline(name: str) -> dict[str, Any]:
        try:
            media_pool = client.get_media_pool()
            timeline_name = ensure_non_empty(name, "name")
            timeline = media_pool.CreateEmptyTimeline(timeline_name)
            if not timeline:
                raise ResolveOperationError(f"Failed to create timeline '{timeline_name}'")
            return ok({"name": timeline.GetName(), "created": True})
        except Exception as e:
            return err(e)

    @server.tool(description="Open/switch to a timeline by name.")
    def resolve_open_timeline(name: str) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = find_timeline_by_name(project, name)
            result = project.SetCurrentTimeline(timeline)
            if not result:
                raise ResolveOperationError(f"Failed to open timeline '{name}'")
            return ok({"name": timeline.GetName(), "opened": bool(result)})
        except Exception as e:
            return err(e)

    @server.tool(description="Get timeline details including track counts.")
    def resolve_get_timeline_info(timeline_name: str | None = None) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            info = {
                "name": timeline.GetName(),
                "fps": timeline.GetSetting("timelineFrameRate") if hasattr(timeline, "GetSetting") else None,
                "start_frame": _safe_get(timeline, "GetStartFrame"),
                "end_frame": _safe_get(timeline, "GetEndFrame"),
                "video_tracks": _safe_get(timeline, "GetTrackCount", "video"),
                "audio_tracks": _safe_get(timeline, "GetTrackCount", "audio"),
                "subtitle_tracks": _safe_get(timeline, "GetTrackCount", "subtitle"),
            }
            return ok(info)
        except Exception as e:
            return err(e)

    @server.tool(description="Append a media pool clip to the current or named timeline. Supports optional start/end frames, track index, and media type.")
    def resolve_append_to_timeline(
        clip_name: str,
        timeline_name: str | None = None,
        start_frame: int | None = None,
        end_frame: int | None = None,
        track_index: int | None = None,
        media_type: str | int | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            if project.GetCurrentTimeline() != timeline:
                project.SetCurrentTimeline(timeline)
            media_pool = project.GetMediaPool()
            clip = _resolve_media_pool_item(media_pool, clip_name)
            clip_info_dict: dict[str, Any] = {"mediaPoolItem": clip}
            if start_frame is not None:
                clip_info_dict["startFrame"] = ensure_positive_int(start_frame, "start_frame", allow_zero=True)
            if end_frame is not None:
                clip_info_dict["endFrame"] = ensure_positive_int(end_frame, "end_frame", allow_zero=True)
            if track_index is not None:
                clip_info_dict["trackIndex"] = ensure_positive_int(track_index, "track_index")
            mt = normalize_media_type(media_type)
            if mt is not None:
                clip_info_dict["mediaType"] = mt
            # If no extra params, Resolve accepts clip directly; dict also works.
            payload = clip_info_dict if len(clip_info_dict) > 1 else clip
            items = media_pool.AppendToTimeline([payload])
            if not items:
                raise ResolveOperationError("AppendToTimeline failed", {"clip_name": clip_name})
            return ok({"timeline": timeline.GetName(), "appended": [timeline_item_info(i) for i in items]})
        except Exception as e:
            return err(e)

    @server.tool(description="Insert a media pool clip into timeline using InsertIntoTimeline (supports recordFrame/trackIndex/mediaType/startFrame/endFrame).")
    def resolve_insert_into_timeline(
        clip_name: str,
        timeline_name: str | None = None,
        record_frame: int | None = None,
        start_frame: int | None = None,
        end_frame: int | None = None,
        track_index: int | None = None,
        media_type: str | int | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            if project.GetCurrentTimeline() != timeline:
                project.SetCurrentTimeline(timeline)
            media_pool = project.GetMediaPool()
            clip = _resolve_media_pool_item(media_pool, clip_name)
            clip_info_dict: dict[str, Any] = {"mediaPoolItem": clip}
            if record_frame is not None:
                clip_info_dict["recordFrame"] = ensure_positive_int(record_frame, "record_frame", allow_zero=True)
            if start_frame is not None:
                clip_info_dict["startFrame"] = ensure_positive_int(start_frame, "start_frame", allow_zero=True)
            if end_frame is not None:
                clip_info_dict["endFrame"] = ensure_positive_int(end_frame, "end_frame", allow_zero=True)
            if track_index is not None:
                clip_info_dict["trackIndex"] = ensure_positive_int(track_index, "track_index")
            mt = normalize_media_type(media_type)
            if mt is not None:
                clip_info_dict["mediaType"] = mt
            # Prefer InsertIntoTimeline if available, else fall back to AppendToTimeline.
            if hasattr(media_pool, "InsertIntoTimeline"):
                items = media_pool.InsertIntoTimeline([clip_info_dict])
            else:
                items = media_pool.AppendToTimeline([clip_info_dict])
            if not items:
                raise ResolveOperationError("Insert/append to timeline failed", {"clip_name": clip_name})
            return ok({"timeline": timeline.GetName(), "inserted": [timeline_item_info(i) for i in items]})
        except Exception as e:
            return err(e)

    @server.tool(description="List timeline items on a track.")
    def resolve_list_timeline_items(track_type: str = "video", track_index: int = 1, timeline_name: str | None = None) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            tt = ensure_non_empty(track_type, "track_type").lower()
            if tt not in {"video", "audio", "subtitle"}:
                raise ResolveValidationError("track_type must be video, audio, or subtitle")
            ensure_positive_int(track_index, "track_index")
            items = timeline.GetItemListInTrack(tt, track_index) or []
            return ok(
                {
                    "timeline": timeline.GetName(),
                    "track_type": tt,
                    "track_index": track_index,
                    "count": len(items),
                    "items": [timeline_item_info(i) for i in items],
                }
            )
        except Exception as e:
            return err(e)

    @server.tool(description="Delete a timeline item by track type/index and item index (1-based).")
    def resolve_delete_timeline_item(
        track_type: str,
        track_index: int,
        item_index: int,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            result = timeline.DeleteClips([item], False) if hasattr(timeline, "DeleteClips") else False
            if not result and hasattr(item, "Delete"):
                # Not a standard API, but be defensive.
                result = item.Delete()
            if not result:
                raise ResolveOperationError("Failed to delete timeline item. Resolve scripting may require ripple delete via UI/API variant.")
            return ok({"deleted": True, "item": timeline_item_info(item)})
        except Exception as e:
            return err(e)

    @server.tool(description="Set timeline item properties (Pan, Tilt, ZoomX, ZoomY, RotationAngle, Opacity, CompositeMode, Speed, RetimeProcess, etc.).")
    def resolve_set_timeline_item_property(
        track_type: str,
        track_index: int,
        item_index: int,
        property_name: str,
        value: Any,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            prop = ensure_non_empty(property_name, "property_name")
            result = item.SetProperty(prop, value)
            if not result:
                raise ResolveOperationError(f"Failed to set property '{prop}'", {"property": prop, "value": value})
            return ok({"item": timeline_item_info(item), "property": prop, "value": value, "set": bool(result)})
        except Exception as e:
            return err(e)

    @server.tool(description="Add a marker to the timeline at a frame.")
    def resolve_add_timeline_marker(
        frame_id: int,
        color: str,
        name: str,
        note: str = "",
        duration: int = 1,
        custom_data: str = "",
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            ensure_positive_int(frame_id, "frame_id", allow_zero=True)
            ensure_positive_int(duration, "duration")
            result = timeline.AddMarker(frame_id, ensure_non_empty(color, "color"), ensure_non_empty(name, "name"), note, duration, custom_data)
            if not result:
                raise ResolveOperationError("Failed to add marker")
            return ok({"timeline": timeline.GetName(), "frame_id": frame_id, "name": name, "color": color, "added": bool(result)})
        except Exception as e:
            return err(e)

    @server.tool(description="Split/cut a timeline item at a frame. Tries common Resolve scripting methods and returns actionable errors if unsupported.")
    def resolve_split_timeline_item(
        track_type: str,
        track_index: int,
        item_index: int,
        frame_id: int,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            ensure_positive_int(frame_id, "frame_id", allow_zero=True)
            # Try known/possible method names across Resolve versions.
            attempts = []
            for obj, method in [(item, "Split"), (timeline, "SplitClip"), (timeline, "SplitItem")]:
                fn = getattr(obj, method, None)
                if callable(fn):
                    try:
                        if obj is item:
                            res = fn(frame_id)
                        else:
                            res = fn(item, frame_id)
                        attempts.append({"method": method, "result": bool(res)})
                        if res:
                            return ok({"split": True, "frame_id": frame_id, "method": method, "item": timeline_item_info(item)})
                    except Exception as ex:
                        attempts.append({"method": method, "error": str(ex)})
            raise ResolveOperationError(
                "Split operation not supported by this Resolve scripting API version/object. "
                "Use Resolve UI blade/edit cut or upgrade scripting API support.",
                {"attempts": attempts},
            )
        except Exception as e:
            return err(e)

    @server.tool(description="Move a timeline item. Attempts SetProperty('Start'/'End'/'Pan' etc. are not position). Best-effort via available API; returns actionable error if unsupported.")
    def resolve_move_timeline_item(
        track_type: str,
        track_index: int,
        item_index: int,
        dest_track_index: int | None = None,
        dest_track_type: str | None = None,
        record_frame: int | None = None,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            attempts = []
            # Some Resolve versions expose MoveClips on timeline/mediaPool? Try common patterns.
            for obj_name, obj in [("timeline", timeline), ("media_pool", project.GetMediaPool())]:
                for method in ("MoveClips", "MoveItems", "MoveClip"):
                    fn = getattr(obj, method, None)
                    if callable(fn):
                        try:
                            # Try a few plausible signatures.
                            payload = {
                                "destTrackIndex": dest_track_index,
                                "destTrackType": (dest_track_type or track_type).lower(),
                                "recordFrame": record_frame,
                            }
                            payload = {k: v for k, v in payload.items() if v is not None}
                            res = fn([item], payload) if payload else fn([item], dest_track_index)
                            attempts.append({"object": obj_name, "method": method, "result": bool(res)})
                            if res:
                                return ok({"moved": True, "attempts": attempts, "item": timeline_item_info(item)})
                        except Exception as ex:
                            attempts.append({"object": obj_name, "method": method, "error": str(ex)})
            raise ResolveOperationError(
                "Timeline item move is not supported by the available Resolve scripting API. "
                "Consider copy/append workflow or move manually in Resolve.",
                {"attempts": attempts, "requested": {"dest_track_index": dest_track_index, "dest_track_type": dest_track_type, "record_frame": record_frame}},
            )
        except Exception as e:
            return err(e)

    @server.tool(description="Apply a transition to a timeline item. Tries AddTransition/AddTake selection methods where available.")
    def resolve_apply_transition(
        track_type: str,
        track_index: int,
        item_index: int,
        transition_name: str,
        start_or_end: str = "end",
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            name = ensure_non_empty(transition_name, "transition_name")
            where = ensure_non_empty(start_or_end, "start_or_end").lower()
            if where not in {"start", "end"}:
                raise ResolveValidationError("start_or_end must be 'start' or 'end'")
            attempts = []
            # Common API: timeline.AddTransition(name, trackType, trackIndex, startFrame) not consistent.
            for obj, method in [(timeline, "AddTransition"), (item, "AddTransition"), (item, "AddFusionComp")]:
                fn = getattr(obj, method, None)
                if callable(fn):
                    try:
                        if method == "AddTransition" and obj is timeline:
                            # best-effort signatures
                            res = fn(name)
                        elif method == "AddTransition":
                            res = fn(name, where == "start")
                        else:
                            continue
                        attempts.append({"method": method, "result": bool(res)})
                        if res:
                            return ok({"applied": True, "transition": name, "where": where, "attempts": attempts})
                    except Exception as ex:
                        attempts.append({"method": method, "error": str(ex)})
            raise ResolveOperationError(
                "Transition application not supported via available scripting methods; apply in Edit page or verify Resolve version API.",
                {"attempts": attempts, "transition_name": name},
            )
        except Exception as e:
            return err(e)


def _safe_get(obj: Any, method: str, *args: Any) -> Any:
    fn = getattr(obj, method, None)
    if not callable(fn):
        return None
    try:
        return fn(*args)
    except Exception:
        return None
