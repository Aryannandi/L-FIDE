"""Project and system tools."""

from __future__ import annotations

from typing import Any

from ..errors import ResolveOperationError, ResolveValidationError, err, ok
from ..resolve_client import ResolveClient
from ..utils import ensure_non_empty


def _safe_call(obj: Any, method: str, *args: Any, **kwargs: Any) -> Any:
    fn = getattr(obj, method, None)
    if not callable(fn):
        raise ResolveOperationError(f"Object does not support {method}")
    return fn(*args, **kwargs)


def register_project_tools(server: Any, client: ResolveClient) -> None:
    @server.tool(description="Get DaVinci Resolve version, product, and current page/project information.")
    def resolve_get_version() -> dict[str, Any]:
        try:
            resolve = client.get_resolve()
            pm = resolve.GetProjectManager()
            project = pm.GetCurrentProject() if pm else None
            timeline = project.GetCurrentTimeline() if project else None
            return ok(
                {
                    "product_name": _safe_call(resolve, "GetProductName"),
                    "version": _safe_call(resolve, "GetVersion"),
                    "version_string": _safe_call(resolve, "GetVersionString"),
                    "current_page": _safe_call(resolve, "GetCurrentPage"),
                    "current_project": _safe_call(project, "GetName") if project else None,
                    "current_timeline": _safe_call(timeline, "GetName") if timeline else None,
                    "connection": client.connection_info,
                }
            )
        except Exception as e:
            return err(e)

    @server.tool(description="Switch DaVinci Resolve to a page: media, cut, edit, fusion, color, fairlight, deliver.")
    def resolve_open_page(page: str) -> dict[str, Any]:
        try:
            resolve = client.get_resolve()
            page_name = ensure_non_empty(page, "page").lower()
            valid = {"media", "cut", "edit", "fusion", "color", "fairlight", "deliver"}
            if page_name not in valid:
                raise ResolveValidationError(f"Invalid page '{page_name}'", {"valid": sorted(valid)})
            result = resolve.OpenPage(page_name)
            if not result:
                raise ResolveOperationError(f"Failed to open page '{page_name}'")
            return ok({"page": page_name, "opened": bool(result)})
        except Exception as e:
            return err(e)

    @server.tool(description="List projects in the current Resolve project manager folder/database.")
    def resolve_list_projects() -> dict[str, Any]:
        try:
            pm = client.get_project_manager()
            projects = pm.GetProjectListInCurrentFolder() or []
            # Resolve may return names or dict-like structures depending on version.
            normalized = []
            for p in projects:
                if isinstance(p, str):
                    normalized.append(p)
                elif isinstance(p, dict) and "Name" in p:
                    normalized.append(p["Name"])
                else:
                    normalized.append(str(p))
            current = pm.GetCurrentProject()
            return ok(
                {
                    "projects": normalized,
                    "count": len(normalized),
                    "current_project": current.GetName() if current else None,
                }
            )
        except Exception as e:
            return err(e)

    @server.tool(description="Open an existing DaVinci Resolve project by name.")
    def resolve_open_project(name: str) -> dict[str, Any]:
        try:
            pm = client.get_project_manager()
            project_name = ensure_non_empty(name, "name")
            project = pm.LoadProject(project_name)
            if not project:
                raise ResolveOperationError(f"Failed to open project '{project_name}'")
            return ok({"name": project.GetName(), "opened": True})
        except Exception as e:
            return err(e)

    @server.tool(description="Create and open a new DaVinci Resolve project.")
    def resolve_create_project(name: str) -> dict[str, Any]:
        try:
            pm = client.get_project_manager()
            project_name = ensure_non_empty(name, "name")
            project = pm.CreateProject(project_name)
            if not project:
                raise ResolveOperationError(
                    f"Failed to create project '{project_name}'. It may already exist or the name may be invalid."
                )
            return ok({"name": project.GetName(), "created": True})
        except Exception as e:
            return err(e)

    @server.tool(description="Save the currently open DaVinci Resolve project.")
    def resolve_save_project() -> dict[str, Any]:
        try:
            project = client.get_current_project()
            # SaveProject exists in scripting API; return value may be bool.
            saved = project.SaveProject() if hasattr(project, "SaveProject") else None
            return ok({"name": project.GetName(), "saved": bool(saved) if saved is not None else True})
        except Exception as e:
            return err(e)

    @server.tool(description="Get current project settings. Optionally pass specific setting keys.")
    def resolve_get_project_settings(keys: list[str] | None = None) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            if keys:
                settings: dict[str, Any] = {}
                for key in keys:
                    k = ensure_non_empty(key, "setting key")
                    settings[k] = project.GetSetting(k)
                return ok({"name": project.GetName(), "settings": settings})
            settings = project.GetSetting() or {}
            return ok({"name": project.GetName(), "settings": settings})
        except Exception as e:
            return err(e)

    @server.tool(description="Set project settings. Common keys: timelineFrameRate, timelineResolutionWidth, timelineResolutionHeight.")
    def resolve_set_project_setting(key: str, value: str) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            k = ensure_non_empty(key, "key")
            if value is None:
                raise ResolveValidationError("value is required")
            result = project.SetSetting(k, str(value))
            if not result:
                raise ResolveOperationError(f"Failed to set project setting '{k}'", {"key": k, "value": value})
            return ok({"name": project.GetName(), "key": k, "value": str(value), "set": bool(result)})
        except Exception as e:
            return err(e)

    @server.tool(description="Set timeline resolution and/or frame rate for the current project.")
    def resolve_set_project_timeline_format(
        width: int | None = None,
        height: int | None = None,
        fps: float | None = None,
    ) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            if width is None and height is None and fps is None:
                raise ResolveValidationError("Provide width/height and/or fps")
            changes: dict[str, Any] = {}
            if width is not None:
                if not isinstance(width, int) or width <= 0:
                    raise ResolveValidationError("width must be a positive integer")
                if not project.SetSetting("timelineResolutionWidth", str(width)):
                    raise ResolveOperationError("Failed to set timelineResolutionWidth")
                changes["timelineResolutionWidth"] = width
            if height is not None:
                if not isinstance(height, int) or height <= 0:
                    raise ResolveValidationError("height must be a positive integer")
                if not project.SetSetting("timelineResolutionHeight", str(height)):
                    raise ResolveOperationError("Failed to set timelineResolutionHeight")
                changes["timelineResolutionHeight"] = height
            if fps is not None:
                if not isinstance(fps, (int, float)) or fps <= 0:
                    raise ResolveValidationError("fps must be a positive number")
                if not project.SetSetting("timelineFrameRate", str(float(fps))):
                    raise ResolveOperationError("Failed to set timelineFrameRate")
                changes["timelineFrameRate"] = float(fps)
            return ok({"name": project.GetName(), "changed": changes})
        except Exception as e:
            return err(e)
