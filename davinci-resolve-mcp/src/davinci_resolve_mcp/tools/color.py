"""Color grading tools."""

from __future__ import annotations

from typing import Any

from ..errors import ResolveOperationError, ResolveValidationError, err, ok
from ..resolve_client import ResolveClient
from ..utils import ensure_non_empty, ensure_positive_int, timeline_item_info
from .timeline import _get_timeline, _get_timeline_item


def _get_color_item(timeline: Any, item_index: int, track_index: int = 1) -> Any:
    # Color tools usually operate on video timeline items; default video track 1.
    return _get_timeline_item(timeline, "video", track_index, item_index)


def register_color_tools(server: Any, client: ResolveClient) -> None:
    @server.tool(description="Get color node count for a timeline video item.")
    def resolve_get_color_node_count(
        item_index: int,
        track_index: int = 1,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_color_item(timeline, item_index, track_index)
            # Resolve API: GetNumNodes may be on item or gallery stills? For timeline item, ColorGroup APIs differ.
            # Common: timeline item has GetNodeGraph? Better: use item.GetNumNodes() if present.
            count = None
            for method in ("GetNumNodes", "GetColorNodeCount"):
                fn = getattr(item, method, None)
                if callable(fn):
                    count = fn()
                    break
            if count is None:
                raise ResolveOperationError("Getting color node count is not supported by this Resolve scripting object/version")
            return ok({"item": timeline_item_info(item), "node_count": count})
        except Exception as e:
            return err(e)

    @server.tool(description="Add a color node to a timeline video item. node_type can be serial/parallel/layer/mixer where supported.")
    def resolve_add_color_node(
        item_index: int,
        track_index: int = 1,
        node_type: str = "serial",
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_color_item(timeline, item_index, track_index)
            nt = ensure_non_empty(node_type, "node_type").lower()
            # Resolve: AddNode(nodeType) on timeline item in some versions; nodeType: "serial", "parallel", "layer", "mixer"
            fn = getattr(item, "AddNode", None)
            if not callable(fn):
                raise ResolveOperationError("AddNode is not supported on timeline item in this Resolve version")
            res = fn(nt)
            if not res:
                raise ResolveOperationError(f"Failed to add {nt} color node")
            return ok({"item": timeline_item_info(item), "node_type": nt, "added": bool(res)})
        except Exception as e:
            return err(e)

    @server.tool(description="Apply a LUT to a timeline video item node.")
    def resolve_apply_lut(
        item_index: int,
        lut_path: str,
        node_index: int = 1,
        track_index: int = 1,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_color_item(timeline, item_index, track_index)
            ensure_positive_int(node_index, "node_index")
            path = ensure_non_empty(lut_path, "lut_path")
            fn = getattr(item, "SetLUT", None)
            if not callable(fn):
                raise ResolveOperationError("SetLUT is not supported on timeline item in this Resolve version")
            res = fn(node_index, path)
            if not res:
                raise ResolveOperationError("Failed to apply LUT", {"lut_path": path, "node_index": node_index})
            return ok({"item": timeline_item_info(item), "node_index": node_index, "lut_path": path, "applied": bool(res)})
        except Exception as e:
            return err(e)

    @server.tool(description="Set CDL/SOP/Sat values on a color node. Values are lists of 3 floats for slope/offset/power and float for saturation.")
    def resolve_set_cdl(
        item_index: int,
        node_index: int = 1,
        track_index: int = 1,
        slope: list[float] | None = None,
        offset: list[float] | None = None,
        power: list[float] | None = None,
        saturation: float | None = None,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_color_item(timeline, item_index, track_index)
            ensure_positive_int(node_index, "node_index")
            changed: dict[str, Any] = {}

            def _validate_triplet(name: str, value: list[float] | None):
                if value is None:
                    return None
                if not isinstance(value, list) or len(value) != 3 or not all(isinstance(v, (int, float)) for v in value):
                    raise ResolveValidationError(f"{name} must be a list of 3 numbers")
                return [float(v) for v in value]

            slope_v = _validate_triplet("slope", slope)
            offset_v = _validate_triplet("offset", offset)
            power_v = _validate_triplet("power", power)
            sat_v = float(saturation) if saturation is not None else None
            if sat_v is not None and not isinstance(saturation, (int, float)):
                raise ResolveValidationError("saturation must be a number")

            # Resolve API varies: SetCDL({NodeIndex, SOP, Sat}), SetNodeColorData, or per-component.
            set_cdl = getattr(item, "SetCDL", None)
            if callable(set_cdl):
                cdl_map: dict[str, Any] = {"NodeIndex": str(node_index)}
                sop = {}
                if slope_v is not None:
                    sop["Slope"] = " ".join(str(v) for v in slope_v)
                if offset_v is not None:
                    sop["Offset"] = " ".join(str(v) for v in offset_v)
                if power_v is not None:
                    sop["Power"] = " ".join(str(v) for v in power_v)
                if sop:
                    cdl_map["SOP"] = sop
                if sat_v is not None:
                    cdl_map["Sat"] = str(sat_v)
                res = set_cdl(cdl_map)
                if not res:
                    raise ResolveOperationError("Failed to set CDL")
                return ok({"item": timeline_item_info(item), "node_index": node_index, "cdl": cdl_map, "set": bool(res)})

            # Fallback: try specific methods.
            for name, value, method in [("slope", slope_v, "SetCDLSlope"), ("offset", offset_v, "SetCDLOffset"), ("power", power_v, "SetCDLPower")]:
                if value is None:
                    continue
                fn = getattr(item, method, None)
                if not callable(fn) or not fn(node_index, *value):
                    raise ResolveOperationError(f"Failed to set CDL {name}")
                changed[name] = value
            if sat_v is not None:
                fn = getattr(item, "SetCDLSaturation", None)
                if not callable(fn) or not fn(node_index, sat_v):
                    raise ResolveOperationError("Failed to set CDL saturation")
                changed["saturation"] = sat_v
            if not changed:
                raise ResolveValidationError("Provide at least one of slope, offset, power, saturation")
            return ok({"item": timeline_item_info(item), "node_index": node_index, "changed": changed})
        except Exception as e:
            return err(e)

    @server.tool(description="Reset all grades and nodes on a timeline item.")
    def resolve_reset_grade(
        item_index: int,
        track_index: int = 1,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_color_item(timeline, item_index, track_index)
            for method in ("ResetAllNodeColors", "ResetNodeColor", "ResetAllGrades"):
                fn = getattr(item, method, None)
                if callable(fn):
                    try:
                        res = fn() if method != "ResetNodeColor" else fn("all")
                    except Exception:
                        res = fn()
                    if res:
                        return ok({"item": timeline_item_info(item), "reset": True, "method": method})
            raise ResolveOperationError("Reset grade not supported by available Resolve scripting API")
        except Exception as e:
            return err(e)

    @server.tool(description="Grab a still from the current timeline video item/frame in the color gallery.")
    def resolve_grab_still(
        item_index: int | None = None,
        track_index: int = 1,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            # Timeline.GrabStill() grabs from current playhead; timeline item specific API varies.
            if item_index is not None:
                item = _get_color_item(timeline, item_index, track_index)
                fn = getattr(item, "GrabStill", None)
                if callable(fn):
                    still = fn()
                    if not still:
                        raise ResolveOperationError("Failed to grab still from timeline item")
                    return ok({"grabbed": True, "item": timeline_item_info(item)})
            fn = getattr(timeline, "GrabStill", None)
            if not callable(fn):
                raise ResolveOperationError("GrabStill not supported by Resolve scripting API")
            still = fn()
            if not still:
                raise ResolveOperationError("Failed to grab still from timeline")
            return ok({"grabbed": True, "timeline": timeline.GetName()})
        except Exception as e:
            return err(e)

    @server.tool(description="Apply a gallery still to a timeline item. Requires album/still identifiers as supported by Resolve API.")
    def resolve_apply_still(
        item_index: int,
        still_label: str,
        album_name: str | None = None,
        track_index: int = 1,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_color_item(timeline, item_index, track_index)
            gallery = project.GetGallery()
            if gallery is None:
                raise ResolveOperationError("Gallery unavailable")
            still_label = ensure_non_empty(still_label, "still_label")
            # Best-effort: find still in albums
            albums = gallery.GetGalleryStillAlbums() or []
            target_still = None
            for album in albums:
                if album_name and album.GetName() != album_name:
                    continue
                stills = album.GetStills() or []
                for still in stills:
                    # Still label API may be GetLabel; fallback to string compare
                    label = None
                    get_label = getattr(gallery, "GetStillLabel", None)
                    if callable(get_label):
                        label = get_label(still)
                    if label == still_label or str(still) == still_label:
                        target_still = still
                        break
                if target_still:
                    break
            if target_still is None:
                raise ResolveOperationError("Still not found in gallery", {"still_label": still_label, "album_name": album_name})
            apply_grade = getattr(item, "ApplyGradeFromDRX", None)
            # Prefer ApplyGradeFromGalleryStill if present
            fn = getattr(item, "ApplyGradeFromGalleryStill", None)
            if callable(fn):
                res = fn(target_still)
                if not res:
                    raise ResolveOperationError("Failed to apply gallery still")
                return ok({"applied": True, "still_label": still_label})
            raise ResolveOperationError("Applying gallery still is not supported by this Resolve scripting API version")
        except Exception as e:
            return err(e)
