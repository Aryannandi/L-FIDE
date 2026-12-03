"""Fusion composition, nodes, and effect tools."""

from __future__ import annotations

from typing import Any

from ..errors import ResolveOperationError, ResolveValidationError, err, ok
from ..resolve_client import ResolveClient
from ..utils import ensure_non_empty, timeline_item_info
from .timeline import _get_timeline, _get_timeline_item


def _get_comp(item: Any) -> Any:
    # TimelineItem may expose GetFusionComp() in newer Resolve or FusionCompIn/LoadFusionComp.
    for method in ("GetFusionComp", "LoadFusionComp", "GetFusionCompByIndex"):
        fn = getattr(item, method, None)
        if callable(fn):
            try:
                comp = fn() if method != "GetFusionCompByIndex" else fn(1)
                if comp:
                    return comp
            except Exception:
                pass
    # Fusion page comp may be available via item.AddFusionComp etc; try AddFusionComp as last resort? no.
    return None


def _ensure_comp(item: Any) -> Any:
    comp = _get_comp(item)
    if comp:
        return comp
    add = getattr(item, "AddFusionComp", None)
    if callable(add):
        comp = add()
        if comp:
            return comp
    raise ResolveOperationError(
        "Could not get or create Fusion composition for timeline item. Ensure item supports Fusion comps and Resolve/Fusion is available."
    )


def _find_tool(comp: Any, tool_name: str) -> Any:
    name = ensure_non_empty(tool_name, "tool_name")
    # Common Fusion script access: comp.FindTool(name)
    fn = getattr(comp, "FindTool", None)
    if callable(fn):
        tool = fn(name)
        if tool:
            return tool
    # Fallback: scan comp.GetToolList()
    get_list = getattr(comp, "GetToolList", None)
    if callable(get_list):
        tools = get_list(False) or {}
        # Can be dict or list
        values = tools.values() if isinstance(tools, dict) else tools
        for tool in values:
            get_attrs = getattr(tool, "GetAttrs", None)
            attrs = get_attrs() if callable(get_attrs) else {}
            tname = attrs.get("TOOLS_Name") or getattr(tool, "Name", None)
            if tname == name:
                return tool
    raise ResolveOperationError(f"Fusion tool not found: {name}", {"tool_name": name})


def _tool_info(tool: Any) -> dict[str, Any]:
    attrs = {}
    get_attrs = getattr(tool, "GetAttrs", None)
    if callable(get_attrs):
        try:
            attrs = get_attrs() or {}
        except Exception:
            attrs = {}
    name = attrs.get("TOOLS_Name") or getattr(tool, "Name", None)
    reg_id = attrs.get("TOOLS_RegID")
    return {"name": name, "reg_id": reg_id, "attrs": {k: v for k, v in attrs.items() if isinstance(k, str) and k.startswith("TOOLS_")}}


def register_fusion_tools(server: Any, client: ResolveClient) -> None:
    @server.tool(description="Create or get a Fusion composition for a timeline item.")
    def resolve_get_or_create_fusion_comp(
        track_type: str,
        track_index: int,
        item_index: int,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            comp = _ensure_comp(item)
            name = None
            get_attrs = getattr(comp, "GetAttrs", None)
            if callable(get_attrs):
                name = (get_attrs() or {}).get("COMPS_Name")
            return ok({"timeline_item": timeline_item_info(item), "composition": {"name": name, "available": True}})
        except Exception as e:
            return err(e)

    @server.tool(description="List Fusion tools/nodes in a timeline item's composition.")
    def resolve_list_fusion_tools(
        track_type: str,
        track_index: int,
        item_index: int,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            comp = _ensure_comp(item)
            get_list = getattr(comp, "GetToolList", None)
            if not callable(get_list):
                raise ResolveOperationError("Fusion comp does not expose GetToolList")
            tools = get_list(False) or {}
            values = list(tools.values()) if isinstance(tools, dict) else list(tools)
            return ok({"count": len(values), "tools": [_tool_info(t) for t in values]})
        except Exception as e:
            return err(e)

    @server.tool(description="Add a Fusion tool/node (e.g., TextPlus, Transform, Merge, Background, FastNoise, Blur, Glow, ColorCorrector, MediaIn, MediaOut) to a timeline item's composition.")
    def resolve_add_fusion_tool(
        track_type: str,
        track_index: int,
        item_index: int,
        tool_type: str,
        tool_name: str | None = None,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            comp = _ensure_comp(item)
            reg_id = ensure_non_empty(tool_type, "tool_type")
            add_tool = getattr(comp, "AddTool", None)
            if not callable(add_tool):
                raise ResolveOperationError("Fusion comp does not expose AddTool")
            # Common signatures: AddTool(id, [addDefaultInputs], [x], [y]) or AddTool(id, 1)
            tool = None
            try:
                tool = add_tool(reg_id, -32768, -32768)
            except Exception:
                tool = add_tool(reg_id)
            if not tool:
                raise ResolveOperationError(f"Failed to add Fusion tool '{reg_id}'")
            if tool_name:
                set_attrs = getattr(tool, "SetAttrs", None)
                if callable(set_attrs):
                    set_attrs({"TOOLS_Name": ensure_non_empty(tool_name, "tool_name")})
            return ok({"added": True, "tool": _tool_info(tool)})
        except Exception as e:
            return err(e)

    @server.tool(description="Delete a Fusion tool/node from a timeline item's composition.")
    def resolve_delete_fusion_tool(
        track_type: str,
        track_index: int,
        item_index: int,
        tool_name: str,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            comp = _ensure_comp(item)
            tool = _find_tool(comp, tool_name)
            # Fusion tools can be deleted via tool.Delete() or comp.RemoveTool? Try common methods.
            for method in ("Delete", "Remove"):
                fn = getattr(tool, method, None)
                if callable(fn):
                    fn()
                    return ok({"deleted": True, "tool_name": tool_name})
            # Fallback: disconnect and hope comp cleanup; not ideal, but report.
            raise ResolveOperationError(f"Could not delete Fusion tool '{tool_name}'; tool has no Delete method")
        except Exception as e:
            return err(e)

    @server.tool(description="Connect Fusion tools by linking an output to an input (e.g., Merge.Background = MediaIn).")
    def resolve_connect_fusion_tools(
        track_type: str,
        track_index: int,
        item_index: int,
        source_tool_name: str,
        target_tool_name: str,
        target_input: str,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            comp = _ensure_comp(item)
            source = _find_tool(comp, source_tool_name)
            target = _find_tool(comp, target_tool_name)
            inp = ensure_non_empty(target_input, "target_input")
            # Fusion scripting: target.Input = source.Output or target[inp] = source
            try:
                target[inp] = source
                return ok({"connected": True, "source": source_tool_name, "target": target_tool_name, "input": inp})
            except Exception:
                pass
            # Alternative
            try:
                setattr(target, inp, source)
                return ok({"connected": True, "source": source_tool_name, "target": target_tool_name, "input": inp})
            except Exception as ex:
                raise ResolveOperationError(f"Failed to connect Fusion tools: {ex}")
        except Exception as e:
            return err(e)

    @server.tool(description="Set a Fusion tool input parameter value.")
    def resolve_set_fusion_tool_input(
        track_type: str,
        track_index: int,
        item_index: int,
        tool_name: str,
        input_name: str,
        value: Any,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            comp = _ensure_comp(item)
            tool = _find_tool(comp, tool_name)
            inp = ensure_non_empty(input_name, "input_name")
            # Common: tool[inp] = value or tool.SetInput(inp, value)
            try:
                tool[inp] = value
                return ok({"set": True, "tool": tool_name, "input": inp, "value": value})
            except Exception:
                pass
            set_input = getattr(tool, "SetInput", None)
            if callable(set_input):
                set_input(inp, value)
                return ok({"set": True, "tool": tool_name, "input": inp, "value": value})
            raise ResolveOperationError(f"Failed to set Fusion input '{inp}' on '{tool_name}'")
        except Exception as e:
            return err(e)

    @server.tool(description="Add or apply a ResolveFX/OFX effect to a timeline item. Uses AddTake/AddEffect where available.")
    def resolve_apply_effect(
        track_type: str,
        track_index: int,
        item_index: int,
        effect_name: str,
        timeline_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            timeline = _get_timeline(project, timeline_name)
            item = _get_timeline_item(timeline, track_type, track_index, item_index)
            name = ensure_non_empty(effect_name, "effect_name")
            attempts = []
            for method in ("AddTake", "AddFusionComp", "AddEffect"):
                fn = getattr(item, method, None)
                if not callable(fn):
                    continue
                try:
                    if method == "AddTake":
                        res = fn(name, "OFX")
                    else:
                        res = fn(name)
                    attempts.append({"method": method, "result": bool(res)})
                    if res:
                        return ok({"applied": True, "effect": name, "method": method})
                except Exception as ex:
                    attempts.append({"method": method, "error": str(ex)})
            raise ResolveOperationError(
                "Could not apply effect via scripting API. Effect may need to be applied through Fusion node creation or Resolve UI.",
                {"effect": name, "attempts": attempts},
            )
        except Exception as e:
            return err(e)
