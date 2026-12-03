from __future__ import annotations

from davinci_resolve_mcp.resolve_client import ResolveClient
from davinci_resolve_mcp.tools.media import register_media_tools
from tests.helpers import register_and_get_tools
from tests.mock_resolve import FakeBmd, MockResolve


def make_client():
    resolve = MockResolve()
    return ResolveClient(bmd_module=FakeBmd(resolve)), resolve


def test_media_bins_and_import():
    client, resolve = make_client()
    tools = register_and_get_tools(register_media_tools, client)

    created = tools["resolve_create_bin"](name="Footage", parent_path=None)
    assert created["ok"]

    imported = tools["resolve_import_media"](paths=["C:/media/a.mov", "C:/media/b.wav"], folder_path="Footage")
    assert imported["ok"]
    assert imported["data"]["imported_count"] == 2

    listed = tools["resolve_list_clips"](folder_path="Footage", recursive=False)
    assert listed["ok"]
    assert listed["data"]["count"] == 2

    meta = tools["resolve_get_clip_metadata"](clip_name="a.mov", folder_path="Footage")
    assert meta["ok"]
    assert meta["data"]["clip"] == "a.mov"

    moved_bin = tools["resolve_create_bin"](name="Audio")
    assert moved_bin["ok"]
    moved = tools["resolve_move_clips"](clip_names=["b.wav"], target_folder_path="Audio", source_folder_path="Footage")
    assert moved["ok"]
    assert tools["resolve_list_clips"](folder_path="Audio")["data"]["count"] == 1


def test_media_validation():
    client, _ = make_client()
    tools = register_and_get_tools(register_media_tools, client)
    bad = tools["resolve_import_media"](paths=[])
    assert bad["ok"] is False
    missing = tools["resolve_get_clip_metadata"](clip_name="missing.mov")
    assert missing["ok"] is False
    assert missing["error"]["code"] == "not_found"
