"""MCP server entrypoint for DaVinci Resolve."""

from __future__ import annotations

import argparse
from typing import Any

from .knowledge import register_knowledge
from .resolve_client import ResolveClient
from .tools import register_all_tools


def create_server(client: ResolveClient | None = None, name: str = "davinci-resolve-mcp") -> Any:
    """Create and configure the MCP server.

    Supports mcp>=1.x FastMCP and mcp>=2.x MCPServer APIs.
    """
    resolve_client = client or ResolveClient()

    server: Any
    try:
        from mcp.server.fastmcp import FastMCP  # type: ignore

        server = FastMCP(name)
    except Exception:
        from mcp.server.mcpserver import MCPServer  # type: ignore

        server = MCPServer(name)

    register_all_tools(server, resolve_client)
    register_knowledge(server)
    # Expose for tests/introspection.
    setattr(server, "_resolve_client", resolve_client)
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="DaVinci Resolve MCP server")
    parser.add_argument(
        "--transport",
        default="stdio",
        choices=["stdio"],
        help="MCP transport. Currently stdio is supported.",
    )
    args = parser.parse_args()

    server = create_server()
    # MCPServer.run and FastMCP.run both support stdio.
    server.run(transport=args.transport)


if __name__ == "__main__":
    main()
