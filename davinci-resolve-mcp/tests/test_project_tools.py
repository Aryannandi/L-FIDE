from __future__ import annotations

from davinci_resolve_mcp.resolve_client import ResolveClient
from davinci_resolve_mcp.tools.project import register_project_tools
from tests.helpers import register_and_get_tools
from tests.mock_resolve import FakeBmd, MockResolve


def make_client():
    resolve = MockResolve()
    return ResolveClient(bmd_module=FakeBmd(resolve)), resolve


def test_project_tools_happy_path():
    client, resolve = make_client()
    tools = register_and_get_tools(register_project_tools, client)

    v = tools["resolve_get_version"]()
    assert v["ok"] is True
    assert v["data"]["product_name"] == "DaVinci Resolve"

    page = tools["resolve_open_page"](page="color")
    assert page["ok"] and page["data"]["page"] == "color"

    listed = tools["resolve_list_projects"]()
    assert "TestProject" in listed["data"]["projects"]

    created = tools["resolve_create_project"](name="NewProj")
    assert created["ok"] and created["data"]["name"] == "NewProj"

    opened = tools["resolve_open_project"](name="NewProj")
    assert opened["ok"]

    saved = tools["resolve_save_project"]()
    assert saved["ok"]

    settings = tools["resolve_get_project_settings"](keys=["timelineFrameRate"])
    assert settings["ok"] and settings["data"]["settings"]["timelineFrameRate"] == "24"

    set_one = tools["resolve_set_project_setting"](key="timelineFrameRate", value="30")
    assert set_one["ok"]

    fmt = tools["resolve_set_project_timeline_format"](width=3840, height=2160, fps=23.976)
    assert fmt["ok"]
    assert resolve.pm.GetCurrentProject().GetSetting("timelineResolutionWidth") == "3840"


def test_project_tools_validation_and_errors():
    client, _ = make_client()
    tools = register_and_get_tools(register_project_tools, client)

    bad_page = tools["resolve_open_page"](page="nope")
    assert bad_page["ok"] is False
    assert bad_page["error"]["code"] == "validation_error"

    missing = tools["resolve_open_project"](name="Missing")
    assert missing["ok"] is False

    bad_fmt = tools["resolve_set_project_timeline_format"]()
    assert bad_fmt["ok"] is False
