"""Tool registration for DaVinci Resolve MCP server."""

from __future__ import annotations

from typing import Any

from ..resolve_client import ResolveClient
from .analysis import register_analysis_tools
from .audio import register_audio_tools
from .color import register_color_tools
from .delivery import register_delivery_tools
from .fusion import register_fusion_tools
from .media import register_media_tools
from .project import register_project_tools
from .timeline import register_timeline_tools


def register_all_tools(server: Any, client: ResolveClient) -> None:
    """Register all Resolve tool groups on an MCP server instance."""
    register_project_tools(server, client)
    register_media_tools(server, client)
    register_timeline_tools(server, client)
    register_audio_tools(server, client)
    register_fusion_tools(server, client)
    register_color_tools(server, client)
    register_delivery_tools(server, client)
    register_analysis_tools(server)
