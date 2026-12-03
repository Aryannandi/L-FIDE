from __future__ import annotations

from davinci_resolve_mcp.resolve_client import ResolveClient
from davinci_resolve_mcp.tools.delivery import register_delivery_tools
from tests.helpers import register_and_get_tools
from tests.mock_resolve import FakeBmd, MockResolve


def make_client():
    resolve = MockResolve()
    return ResolveClient(bmd_module=FakeBmd(resolve)), resolve


def test_delivery_tools():
    client, _ = make_client()
    tools = register_and_get_tools(register_delivery_tools, client)

    presets = tools["resolve_get_render_presets"]()
    assert presets["ok"]
    assert "YouTube 1080p" in presets["data"]["presets"]

    fmt = tools["resolve_set_render_format_codec"](format_name="mp4", codec="H264")
    assert fmt["ok"]

    settings = tools["resolve_set_render_settings"](settings={"TargetDir": "C:/renders", "CustomName": "out"})
    assert settings["ok"]

    job = tools["resolve_add_render_job"](preset_name="YouTube 1080p")
    assert job["ok"]
    job_id = job["data"]["job_id"]

    start = tools["resolve_start_render"](job_ids=[job_id])
    assert start["ok"]

    status = tools["resolve_get_render_status"](job_id=job_id)
    assert status["ok"] and status["data"]["status"]["JobId"] == job_id

    stop = tools["resolve_stop_render"]()
    assert stop["ok"]

    deleted = tools["resolve_delete_render_jobs"](job_id=job_id)
    assert deleted["ok"]


def test_delivery_validation():
    client, _ = make_client()
    tools = register_and_get_tools(register_delivery_tools, client)
    bad = tools["resolve_set_render_settings"](settings={})
    assert bad["ok"] is False
    assert bad["error"]["code"] == "validation_error"
