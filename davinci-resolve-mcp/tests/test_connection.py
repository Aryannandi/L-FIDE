from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from davinci_resolve_mcp.errors import ResolveConnectionError
from davinci_resolve_mcp.resolve_client import ResolveClient, discover_resolve_script_paths


class FakeBmd:
    def __init__(self, resolve=None):
        self._resolve = resolve

    def scriptapp(self, name):
        assert name == "Resolve"
        return self._resolve


def test_discover_paths_includes_env(monkeypatch):
    monkeypatch.setenv("RESOLVE_SCRIPT_API", "/tmp/resolve/modules")
    monkeypatch.setenv("RESOLVE_SCRIPT_LIB", "/tmp/resolve/fusionscript")
    paths = discover_resolve_script_paths()
    assert Path("/tmp/resolve/modules") in paths["module_paths"]
    assert Path("/tmp/resolve/fusionscript") in paths["lib_paths"]


def test_connect_success_with_injected_module():
    resolve = object()
    client = ResolveClient(bmd_module=FakeBmd(resolve=resolve))
    assert client.connect() is resolve
    assert client.get_resolve() is resolve
    assert client.is_connected


def test_connect_missing_resolve_raises():
    client = ResolveClient(bmd_module=FakeBmd(resolve=None))
    with pytest.raises(ResolveConnectionError) as exc:
        client.connect()
    assert "External Scripting" in str(exc.value)


def test_import_failure_has_actionable_message(monkeypatch):
    client = ResolveClient()
    real_import_module = __import__("importlib").import_module

    def fake_import_module(name, package=None):
        if name == "DaVinciResolveScript":
            raise ImportError("nope")
        return real_import_module(name, package)

    monkeypatch.setattr("davinci_resolve_mcp.resolve_client.importlib.import_module", fake_import_module)
    monkeypatch.delitem(sys.modules, "DaVinciResolveScript", raising=False)
    with pytest.raises(ResolveConnectionError) as exc:
        client.connect()
    msg = str(exc.value)
    assert "RESOLVE_SCRIPT_API" in msg
    assert "External Scripting" in msg
