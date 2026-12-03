from __future__ import annotations

from davinci_resolve_mcp.resolve_client import ResolveClient
from davinci_resolve_mcp.tools.fusion import register_fusion_tools
from davinci_resolve_mcp.tools.media import register_media_tools
from davinci_resolve_mcp.tools.timeline import register_timeline_tools
from tests.helpers import register_and_get_tools
from tests.mock_resolve import FakeBmd, MockResolve


def make_client():
    resolve = MockResolve()
    return ResolveClient(bmd_module=FakeBmd(resolve)), resolve


def test_fusion_tools():
    client, _ = make_client()
    media = register_and_get_tools(register_media_tools, client)
    timeline = register_and_get_tools(register_timeline_tools, client)
    fusion = register_and_get_tools(register_fusion_tools, client)

    media["resolve_import_media"](paths=["C:/media/clip.mov"])
    timeline["resolve_create_timeline"](name="Seq01")
    timeline["resolve_append_to_timeline"](clip_name="clip.mov", timeline_name="Seq01")

    comp = fusion["resolve_get_or_create_fusion_comp"](track_type="video", track_index=1, item_index=1, timeline_name="Seq01")
    assert comp["ok"]

    added = fusion["resolve_add_fusion_tool"](track_type="video", track_index=1, item_index=1, tool_type="TextPlus", tool_name="Title", timeline_name="Seq01")
    assert added["ok"]
    assert added["data"]["tool"]["name"] == "Title"

    listed = fusion["resolve_list_fusion_tools"](track_type="video", track_index=1, item_index=1, timeline_name="Seq01")
    assert listed["ok"] and listed["data"]["count"] >= 1

    set_in = fusion["resolve_set_fusion_tool_input"](track_type="video", track_index=1, item_index=1, tool_name="Title", input_name="StyledText", value="Hello", timeline_name="Seq01")
    assert set_in["ok"]

    bg = fusion["resolve_add_fusion_tool"](track_type="video", track_index=1, item_index=1, tool_type="Background", tool_name="BG", timeline_name="Seq01")
    assert bg["ok"]
    conn = fusion["resolve_connect_fusion_tools"](track_type="video", track_index=1, item_index=1, source_tool_name="BG", target_tool_name="Title", target_input="EffectMask", timeline_name="Seq01")
    assert conn["ok"]
