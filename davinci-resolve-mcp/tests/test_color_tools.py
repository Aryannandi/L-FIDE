from __future__ import annotations

from davinci_resolve_mcp.resolve_client import ResolveClient
from davinci_resolve_mcp.tools.color import register_color_tools
from davinci_resolve_mcp.tools.media import register_media_tools
from davinci_resolve_mcp.tools.timeline import register_timeline_tools
from tests.helpers import register_and_get_tools
from tests.mock_resolve import FakeBmd, MockResolve


def make_client():
    resolve = MockResolve()
    return ResolveClient(bmd_module=FakeBmd(resolve)), resolve


def test_color_tools():
    client, _ = make_client()
    media = register_and_get_tools(register_media_tools, client)
    timeline = register_and_get_tools(register_timeline_tools, client)
    color = register_and_get_tools(register_color_tools, client)

    media["resolve_import_media"](paths=["C:/media/clip.mov"])
    timeline["resolve_create_timeline"](name="Seq01")
    timeline["resolve_append_to_timeline"](clip_name="clip.mov", timeline_name="Seq01")

    add = color["resolve_add_color_node"](item_index=1, track_index=1, node_type="serial", timeline_name="Seq01")
    assert add["ok"]

    count = color["resolve_get_color_node_count"](item_index=1, track_index=1, timeline_name="Seq01")
    assert count["ok"] and count["data"]["node_count"] == 1

    lut = color["resolve_apply_lut"](item_index=1, lut_path="C:/luts/test.cube", node_index=1, track_index=1, timeline_name="Seq01")
    assert lut["ok"]

    cdl = color["resolve_set_cdl"](item_index=1, node_index=1, slope=[1, 1, 1], offset=[0, 0, 0], power=[1, 1, 1], saturation=1.0, timeline_name="Seq01")
    assert cdl["ok"]

    reset = color["resolve_reset_grade"](item_index=1, track_index=1, timeline_name="Seq01")
    assert reset["ok"]

    bad = color["resolve_set_cdl"](item_index=1, node_index=1, slope=[1, 2], timeline_name="Seq01")
    assert bad["ok"] is False
    assert bad["error"]["code"] == "validation_error"
