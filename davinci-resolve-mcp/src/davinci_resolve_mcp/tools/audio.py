"""Audio and music tools."""

from __future__ import annotations

from typing import Any

from ..errors import ResolveOperationError, ResolveValidationError, err, ok
from ..resolve_client import ResolveClient
from ..utils import ensure_non_empty, ensure_positive_int, timeline_item_info
from .timeline import _get_timeline, _get_timeline_item, _resolve_media_pool_item


def _get_audio_item(timeline: Any, track_index: int, item_index: int) -> Any:
    return _get_timeline_item(timeline, "audio", track_index, item_index)


def register_audio_tools(server: Any, client: ResolveClient) -> None:
    @server.tool(description="Add an audio track (or subtitle/video depending on Resolve version support) to the timeline.")
    def resolve_add_audio_track(track_type: str = "audio", timeline_name: str | None = None) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            tt = ensure_non_empty(track_type, "track_type").lower()
            if tt not in {"audio", "video", "subtitle"}:
                raise ResolveValidationError("track_type must be audio, video, or subtitle")
            # Resolve API: AddTrack("audio"|"video"|"sub")
            resolve_tt = "sub" if tt == "subtitle" else tt
            result = timeline.AddTrack(resolve_tt)
            if not result:
                raise ResolveOperationError(f"Failed to add {tt} track")
            return ok({"timeline": timeline.GetName(), "track_type": tt, "added": bool(result), "track_count": timeline.GetTrackCount(resolve_tt)})
        except Exception as e:
            return err(e)

    @server.tool(description="Delete an audio/video/subtitle track by type and 1-based index.")
    def resolve_delete_track(track_type: str, track_index: int, timeline_name: str | None = None) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            tt = ensure_non_empty(track_type, "track_type").lower()
            if tt not in {"audio", "video", "subtitle"}:
                raise ResolveValidationError("track_type must be audio, video, or subtitle")
            ensure_positive_int(track_index, "track_index")
            resolve_tt = "sub" if tt == "subtitle" else tt
            result = timeline.DeleteTrack(resolve_tt, track_index)
            if not result:
                raise ResolveOperationError(f"Failed to delete {tt} track {track_index}")
            return ok({"timeline": timeline.GetName(), "track_type": tt, "track_index": track_index, "deleted": bool(result)})
        except Exception as e:
            return err(e)

    @server.tool(description="Place an audio clip (music/SFX/voiceover) from media pool onto a specific audio track.")
    def resolve_place_audio_clip(
        clip_name: str,
        track_index: int,
        timeline_name: str | None = None,
        start_frame: int | None = None,
        end_frame: int | None = None,
        record_frame: int | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            if project.GetCurrentTimeline() != timeline:
                project.SetCurrentTimeline(timeline)
            media_pool = project.GetMediaPool()
            clip = _resolve_media_pool_item(media_pool, clip_name)
            ensure_positive_int(track_index, "track_index")
            info: dict[str, Any] = {"mediaPoolItem": clip, "trackIndex": track_index, "mediaType": 2}
            if start_frame is not None:
                info["startFrame"] = ensure_positive_int(start_frame, "start_frame", allow_zero=True)
            if end_frame is not None:
                info["endFrame"] = ensure_positive_int(end_frame, "end_frame", allow_zero=True)
            if record_frame is not None and hasattr(media_pool, "InsertIntoTimeline"):
                info["recordFrame"] = ensure_positive_int(record_frame, "record_frame", allow_zero=True)
                items = media_pool.InsertIntoTimeline([info])
            else:
                items = media_pool.AppendToTimeline([info])
            if not items:
                raise ResolveOperationError("Failed to place audio clip on timeline")
            return ok({"timeline": timeline.GetName(), "track_index": track_index, "items": [timeline_item_info(i) for i in items]})
        except Exception as e:
            return err(e)

    @server.tool(description="Set audio clip volume/property. property_name defaults to 'Volume'.")
    def resolve_set_audio_clip_property(
        track_index: int,
        item_index: int,
        property_name: str = "Volume",
        value: Any = 0.0,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_audio_item(timeline, track_index, item_index)
            prop = ensure_non_empty(property_name, "property_name")
            result = item.SetProperty(prop, value)
            if not result:
                raise ResolveOperationError(f"Failed to set audio property '{prop}'")
            return ok({"item": timeline_item_info(item), "property": prop, "value": value, "set": bool(result)})
        except Exception as e:
            return err(e)

    @server.tool(description="Set audio track volume. Falls back to setting Volume on all items if track SetProperty is unavailable.")
    def resolve_set_audio_track_volume(
        track_index: int,
        volume: float,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            ensure_positive_int(track_index, "track_index")
            if not isinstance(volume, (int, float)):
                raise ResolveValidationError("volume must be a number")
            # Resolve scripting: timeline.SetTrackProperty? not standard. Try common variants.
            attempts = []
            for method in ("SetTrackProperty", "SetTrackVolume"):
                fn = getattr(timeline, method, None)
                if callable(fn):
                    try:
                        if method == "SetTrackProperty":
                            res = fn("audio", track_index, "Volume", volume)
                        else:
                            res = fn("audio", track_index, volume)
                        attempts.append({"method": method, "result": bool(res)})
                        if res:
                            return ok({"track_index": track_index, "volume": volume, "set": True, "method": method})
                    except Exception as ex:
                        attempts.append({"method": method, "error": str(ex)})
            # Fallback: set volume on all items.
            items = timeline.GetItemListInTrack("audio", track_index) or []
            changed = 0
            for item in items:
                if hasattr(item, "SetProperty") and item.SetProperty("Volume", volume):
                    changed += 1
            return ok(
                {
                    "track_index": track_index,
                    "volume": volume,
                    "set": changed > 0,
                    "fallback": "applied_to_items",
                    "items_changed": changed,
                    "attempts": attempts,
                }
            )
        except Exception as e:
            return err(e)

    @server.tool(description="Mute or unmute an audio track.")
    def resolve_mute_audio_track(track_index: int, mute: bool = True, timeline_name: str | None = None) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            ensure_positive_int(track_index, "track_index")
            for method in ("SetTrackEnable", "SetTrackMute"):
                fn = getattr(timeline, method, None)
                if callable(fn):
                    try:
                        if method == "SetTrackEnable":
                            res = fn("audio", track_index, not bool(mute))
                        else:
                            res = fn("audio", track_index, bool(mute))
                        if res:
                            return ok({"track_index": track_index, "mute": bool(mute), "set": True, "method": method})
                    except Exception:
                        pass
            raise ResolveOperationError("Mute/unmute not supported by available Resolve scripting API")
        except Exception as e:
            return err(e)

    @server.tool(description="Solo or unsolo an audio track (if supported by Resolve scripting API).")
    def resolve_solo_audio_track(track_index: int, solo: bool = True, timeline_name: str | None = None) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            ensure_positive_int(track_index, "track_index")
            fn = getattr(timeline, "SetTrackSolo", None)
            if not callable(fn):
                raise ResolveOperationError("SetTrackSolo is not supported by this Resolve scripting API version")
            res = fn("audio", track_index, bool(solo))
            if not res:
                raise ResolveOperationError("Failed to set track solo")
            return ok({"track_index": track_index, "solo": bool(solo), "set": bool(res)})
        except Exception as e:
            return err(e)
