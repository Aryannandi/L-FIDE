"""DaVinci Resolve scripting API connection and high-level accessors."""

from __future__ import annotations

import importlib
import os
import platform
import sys
from pathlib import Path
from typing import Any

from .errors import ResolveConnectionError, ResolveNotFoundError, ResolveOperationError


DEFAULT_SCRIPT_PATHS = {
    "Windows": [
        Path(r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\Modules"),
    ],
    "Darwin": [
        Path("/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules"),
    ],
    "Linux": [
        Path("/opt/resolve/Developer/Scripting/Modules"),
        Path.home() / ".local/share/DaVinciResolve/Developer/Scripting/Modules",
    ],
}

DEFAULT_LIB_PATHS = {
    "Windows": [
        Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"),
    ],
    "Darwin": [
        Path("/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"),
    ],
    "Linux": [
        Path("/opt/resolve/libs/Fusion/fusionscript.so"),
    ],
}


def _dedupe_paths(paths: list[Path]) -> list[Path]:
    seen: set[str] = set()
    result: list[Path] = []
    for p in paths:
        key = str(p)
        if key in seen:
            continue
        seen.add(key)
        result.append(p)
    return result


def discover_resolve_script_paths() -> dict[str, list[Path]]:
    """Discover candidate module/lib paths from env vars and platform defaults."""
    system = platform.system()
    env_api = os.environ.get("RESOLVE_SCRIPT_API")
    env_lib = os.environ.get("RESOLVE_SCRIPT_LIB")

    module_candidates: list[Path] = []
    lib_candidates: list[Path] = []

    if env_api:
        module_candidates.append(Path(env_api))
    module_candidates.extend(DEFAULT_SCRIPT_PATHS.get(system, []))

    if env_lib:
        lib_candidates.append(Path(env_lib))
    lib_candidates.extend(DEFAULT_LIB_PATHS.get(system, []))

    return {
        "module_paths": _dedupe_paths(module_candidates),
        "lib_paths": _dedupe_paths(lib_candidates),
    }


def _ensure_on_sys_path(path: Path) -> None:
    path_str = str(path)
    if path.exists() and path_str not in sys.path:
        sys.path.insert(0, path_str)


class ResolveClient:
    """Lazy connection wrapper around DaVinci Resolve scripting API."""

    def __init__(self, bmd_module: Any | None = None, resolve: Any | None = None):
        self._bmd_module = bmd_module
        self._resolve = resolve
        self._connection_info: dict[str, Any] = {}

    @property
    def is_connected(self) -> bool:
        return self._resolve is not None

    @property
    def connection_info(self) -> dict[str, Any]:
        return dict(self._connection_info)

    def _import_bmd_module(self) -> Any:
        if self._bmd_module is not None:
            return self._bmd_module

        discovered = discover_resolve_script_paths()
        module_paths = discovered["module_paths"]
        lib_paths = discovered["lib_paths"]
        existing_module_paths = [p for p in module_paths if p.exists()]
        existing_lib_paths = [p for p in lib_paths if p.exists()]

        # Help the runtime find fusionscript.dll/.so when the module is imported.
        for lib in existing_lib_paths:
            lib_dir = lib.parent if lib.is_file() else lib
            lib_dir_str = str(lib_dir)
            if lib_dir.exists() and lib_dir_str not in os.environ.get("PATH", "") and platform.system() == "Windows":
                os.environ["PATH"] = lib_dir_str + os.pathsep + os.environ.get("PATH", "")
            # Also set RESOLVE_SCRIPT_LIB if user didn't; harmless and useful.
            if "RESOLVE_SCRIPT_LIB" not in os.environ and lib.exists():
                os.environ["RESOLVE_SCRIPT_LIB"] = str(lib)

        for p in existing_module_paths:
            _ensure_on_sys_path(p)
            # Some installs expect RESOLVE_SCRIPT_API to be set.
            if "RESOLVE_SCRIPT_API" not in os.environ:
                os.environ["RESOLVE_SCRIPT_API"] = str(p)

        try:
            module = importlib.import_module("DaVinciResolveScript")
        except Exception as exc:  # pragma: no cover - exercised via mocked behavior
            raise ResolveConnectionError(
                "Could not import DaVinciResolveScript. Ensure DaVinci Resolve is installed, "
                "External Scripting is enabled (Preferences > System > General > External scripting using), "
                "and RESOLVE_SCRIPT_API/RESOLVE_SCRIPT_LIB are set if needed.",
                details={
                    "platform": platform.system(),
                    "module_candidates": [str(p) for p in module_paths],
                    "existing_module_candidates": [str(p) for p in existing_module_paths],
                    "lib_candidates": [str(p) for p in lib_paths],
                    "existing_lib_candidates": [str(p) for p in existing_lib_paths],
                    "python_executable": sys.executable,
                    "import_error": str(exc),
                },
            ) from exc

        self._bmd_module = module
        self._connection_info.update(
            {
                "module": getattr(module, "__file__", "DaVinciResolveScript"),
                "module_candidates": [str(p) for p in module_paths],
                "lib_candidates": [str(p) for p in lib_paths],
            }
        )
        return module

    def connect(self, force: bool = False) -> Any:
        """Connect to a running DaVinci Resolve instance."""
        if self._resolve is not None and not force:
            return self._resolve

        module = self._import_bmd_module()
        script_app = getattr(module, "scriptapp", None)
        if script_app is None:
            raise ResolveConnectionError(
                "DaVinciResolveScript module loaded but has no scriptapp. Check Resolve scripting installation."
            )

        resolve = script_app("Resolve")
        if resolve is None:
            raise ResolveConnectionError(
                "Could not connect to DaVinci Resolve. Make sure Resolve is running and "
                "External Scripting is set to 'Local' or 'Network' in Preferences > System > General.",
                details=self.connection_info,
            )

        self._resolve = resolve
        try:
            pm = resolve.GetProjectManager()
            project = pm.GetCurrentProject() if pm else None
            self._connection_info.update(
                {
                    "connected": True,
                    "product_name": _safe_call(resolve, "GetProductName"),
                    "version": _safe_call(resolve, "GetVersionString"),
                    "current_project": _safe_call(project, "GetName") if project else None,
                }
            )
        except Exception:
            self._connection_info["connected"] = True
        return resolve

    def get_resolve(self) -> Any:
        return self.connect()

    def get_project_manager(self) -> Any:
        resolve = self.get_resolve()
        pm = resolve.GetProjectManager()
        if pm is None:
            raise ResolveConnectionError("Resolve Project Manager unavailable.")
        return pm

    def get_current_project(self) -> Any:
        pm = self.get_project_manager()
        project = pm.GetCurrentProject()
        if project is None:
            raise ResolveNotFoundError(
                "No project is currently open in DaVinci Resolve. Open or create a project first."
            )
        return project

    def get_media_pool(self) -> Any:
        project = self.get_current_project()
        media_pool = project.GetMediaPool()
        if media_pool is None:
            raise ResolveOperationError("Media Pool unavailable for current project.")
        return media_pool

    def get_current_timeline(self, required: bool = True) -> Any:
        project = self.get_current_project()
        timeline = project.GetCurrentTimeline()
        if timeline is None and required:
            raise ResolveNotFoundError("No current timeline. Create or open a timeline first.")
        return timeline

    def get_fusion(self) -> Any:
        resolve = self.get_resolve()
        fusion = resolve.Fusion()
        if fusion is None:
            raise ResolveOperationError("Fusion is unavailable. Ensure Fusion page/features are available.")
        return fusion


def _safe_call(obj: Any, method: str, *args: Any, **kwargs: Any) -> Any:
    fn = getattr(obj, method, None)
    if not callable(fn):
        return None
    try:
        return fn(*args, **kwargs)
    except Exception:
        return None
