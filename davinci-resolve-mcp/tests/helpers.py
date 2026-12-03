from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class FakeServer:
    tools: dict[str, Callable[..., Any]]

    def __init__(self):
        self.tools = {}

    def tool(self, *args, **kwargs):
        # Supports @server.tool(...) and @server.tool
        if args and callable(args[0]) and len(args) == 1 and not kwargs:
            fn = args[0]
            self.tools[fn.__name__] = fn
            return fn

        def decorator(fn):
            self.tools[fn.__name__] = fn
            return fn

        return decorator


def register_and_get_tools(register_fn, client):
    server = FakeServer()
    register_fn(server, client)
    return server.tools
