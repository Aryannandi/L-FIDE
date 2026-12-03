from __future__ import annotations

from davinci_resolve_mcp.resolve_client import ResolveClient
from davinci_resolve_mcp.server import create_server
from tests.mock_resolve import FakeBmd, MockResolve


def test_knowledge_resources_and_prompts_registered():
    client = ResolveClient(bmd_module=FakeBmd(MockResolve()))
    server = create_server(client=client)

    # MCPServer internals
    resources = getattr(server._resource_manager, "_resources", {})
    templates = getattr(server._resource_manager, "_templates", {})
    prompts = getattr(server._prompt_manager, "_prompts", {})

    assert "resolve://guides/editing-rules" in resources
    assert "resolve://guides/sound-design" in resources
    assert "resolve://guides/fusion-vfx" in resources
    assert "auto_edit_video" in prompts

    # Ensure content is meaningful
    rules = resources["resolve://guides/editing-rules"]
    # FunctionResource stores fn; call it
    text = rules.fn() if hasattr(rules, "fn") else None
    assert isinstance(text, str)
    assert "Walter Murch" in text
    assert "Rule of Six" in text

    prompt = prompts["auto_edit_video"]
    prompt_text = prompt.fn(media_path="C:/media/a.mp4") if hasattr(prompt, "fn") else ""
    assert "transcribe_media" in prompt_text
    assert "detect_silences" in prompt_text
    assert "resolve_append_to_timeline" in prompt_text
