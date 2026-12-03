from __future__ import annotations

from davinci_resolve_mcp.resolve_client import ResolveClient
from davinci_resolve_mcp.tools.media import register_media_tools
from davinci_resolve_mcp.tools.timeline import register_timeline_tools
from tests.helpers import register_and_get_tools
from tests.mock_resolve import FakeBmd, MockResolve


def make_client():
    resolve = MockResolve()
    return ResolveClient(bmd_module=FakeBmd(resolve)), resolve


def test_timeline_and_edit_tools():
    client, _ = make_client()
    media = register_and_get_tools(register_media_tools, client)
    timeline = register_and_get_tools(register_timeline_tools, client)

    assert media["resolve_import_media"](paths=["C:/media/clip.mov"])["ok"]
    created = timeline["resolve_create_timeline"](name="Seq01")
    assert created["ok"]
    assert timeline["resolve_open_timeline"](name="Seq01")["ok"]

    appended = timeline["resolve_append_to_timeline"](clip_name="clip.mov", timeline_name="Seq01", track_index=1, media_type="video")
    assert appended["ok"]
    assert appended["data"]["appended"][0]["name"] == "clip.mov"

    listed = timeline["resolve_list_timeline_items"](track_type="video", track_index=1, timeline_name="Seq01")
    assert listed["ok"] and listed["data"]["count"] == 1

    prop = timeline["resolve_set_timeline_item_property"](track_type="video", track_index=1, item_index=1, property_name="ZoomX", value=1.2, timeline_name="Seq01")
    assert prop["ok"]
    assert prop["data"]["value"] == 1.2

    marker = timeline["resolve_add_timeline_marker"](frame_id=10, color="Red", name="Hit", note="note", duration=1, timeline_name="Seq01")
    assert marker["ok"]

    delete = timeline["resolve_delete_timeline_item"](track_type="video", track_index=1, item_index=1, timeline_name="Seq01")
    assert delete["ok"]
    assert timeline["resolve_list_timeline_items"](track_type="video", track_index=1, timeline_name="Seq01")["data"]["count"] == 0


def test_timeline_unsupported_operations_return_actionable_errors():
    client, _ = make_client()
    media = register_and_get_tools(register_media_tools, client)
    timeline = register_and_get_tools(register_timeline_tools, client)
    media["resolve_import_media"](paths=["C:/media/clip.mov"])
    timeline["resolve_create_timeline"](name="Seq01")
    timeline["resolve_append_to_timeline"](clip_name="clip.mov", timeline_name="Seq01")

    split = timeline["resolve_split_timeline_item"](track_type="video", track_index=1, item_index=1, frame_id=5, timeline_name="Seq01")
    assert split["ok"] is False
    assert "not supported" in split["error"]["message"].lower()

    move = timeline["resolve_move_timeline_item"](track_type="video", track_index=1, item_index=1, dest_track_index=2, timeline_name="Seq01")
    assert move["ok"] is False
