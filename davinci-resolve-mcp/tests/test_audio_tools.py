from __future__ import annotations

from davinci_resolve_mcp.resolve_client import ResolveClient
from davinci_resolve_mcp.tools.audio import register_audio_tools
from davinci_resolve_mcp.tools.media import register_media_tools
from davinci_resolve_mcp.tools.timeline import register_timeline_tools
from tests.helpers import register_and_get_tools
from tests.mock_resolve import FakeBmd, MockResolve


def make_client():
    resolve = MockResolve()
    return ResolveClient(bmd_module=FakeBmd(resolve)), resolve


def test_audio_tools():
    client, _ = make_client()
    media = register_and_get_tools(register_media_tools, client)
    timeline = register_and_get_tools(register_timeline_tools, client)
    audio = register_and_get_tools(register_audio_tools, client)

    media["resolve_import_media"](paths=["C:/media/music.wav"])
    timeline["resolve_create_timeline"](name="Seq01")
    timeline["resolve_open_timeline"](name="Seq01")

    add_track = audio["resolve_add_audio_track"](track_type="audio", timeline_name="Seq01")
    assert add_track["ok"]

    placed = audio["resolve_place_audio_clip"](clip_name="music.wav", track_index=1, timeline_name="Seq01")
    assert placed["ok"]

    prop = audio["resolve_set_audio_clip_property"](track_index=1, item_index=1, property_name="Volume", value=-6.0, timeline_name="Seq01")
    assert prop["ok"]
    assert prop["data"]["value"] == -6.0

    vol = audio["resolve_set_audio_track_volume"](track_index=1, volume=-3.0, timeline_name="Seq01")
    assert vol["ok"]

    mute = audio["resolve_mute_audio_track"](track_index=1, mute=True, timeline_name="Seq01")
    # our mock lacks SetTrackEnable/SetTrackMute; tool should return error
    assert mute["ok"] is False
    assert mute["error"]["code"] == "operation_failed"
