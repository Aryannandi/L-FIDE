"""Render and delivery tools."""

from __future__ import annotations

from typing import Any

from ..errors import ResolveOperationError, ResolveValidationError, err, ok
from ..resolve_client import ResolveClient
from ..utils import ensure_non_empty


def register_delivery_tools(server: Any, client: ResolveClient) -> None:
    @server.tool(description="List available render presets, formats, and codecs for the current project.")
    def resolve_get_render_presets() -> dict[str, Any]:
        try:
            project = client.get_current_project()
            presets = project.GetRenderPresetList() or []
            formats = project.GetRenderFormats() or {}
            codecs = project.GetRenderCodecs() or {}
            # Resolve returns dicts keyed by format name/code
            return ok(
                {
                    "presets": presets,
                    "formats": formats,
                    "codecs": codecs,
                }
            )
        except Exception as e:
            return err(e)

    @server.tool(description="Set render settings on the current project. Pass a dict of settings accepted by SetRenderSettings.")
    def resolve_set_render_settings(settings: dict[str, Any]) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            if not isinstance(settings, dict) or not settings:
                raise ResolveValidationError("settings must be a non-empty object")
            result = project.SetRenderSettings(settings)
            if not result:
                raise ResolveOperationError("Failed to set render settings", {"settings": settings})
            current = project.GetRenderSettings() if hasattr(project, "GetRenderSettings") else {}
            return ok({"set": bool(result), "settings": current})
        except Exception as e:
            return err(e)

    @server.tool(description="Set current render format and codec.")
    def resolve_set_render_format_codec(format_name: str, codec: str) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            fmt = ensure_non_empty(format_name, "format_name")
            cdc = ensure_non_empty(codec, "codec")
            res_fmt = project.SetCurrentRenderFormatAndCodec(fmt, cdc)
            if not res_fmt:
                raise ResolveOperationError("Failed to set render format/codec", {"format": fmt, "codec": cdc})
            return ok({"format": fmt, "codec": cdc, "set": bool(res_fmt)})
        except Exception as e:
            return err(e)

    @server.tool(description="Add a render job using current render settings, optionally with a preset name.")
    def resolve_add_render_job(preset_name: str | None = None) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            if preset_name:
                preset = ensure_non_empty(preset_name, "preset_name")
                loaded = project.LoadRenderPreset(preset)
                if not loaded:
                    raise ResolveOperationError(f"Failed to load render preset '{preset}'")
            job_id = project.AddRenderJob()
            if not job_id:
                raise ResolveOperationError("Failed to add render job")
            return ok({"job_id": job_id, "added": True})
        except Exception as e:
            return err(e)

    @server.tool(description="Start rendering all queued jobs or specific job IDs.")
    def resolve_start_render(job_ids: list[str] | None = None, is_interactive_mode: bool = False) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            if job_ids:
                if not isinstance(job_ids, list) or not all(isinstance(j, str) and j.strip() for j in job_ids):
                    raise ResolveValidationError("job_ids must be a list of non-empty strings")
                result = project.StartRendering(job_ids, is_interactive_mode)
            else:
                # Some API versions take no args for all jobs.
                try:
                    result = project.StartRendering(is_interactive_mode=is_interactive_mode)
                except TypeError:
                    result = project.StartRendering()
            if not result:
                raise ResolveOperationError("Failed to start rendering")
            return ok({"started": bool(result), "job_ids": job_ids})
        except Exception as e:
            return err(e)

    @server.tool(description="Get render status for a job ID, or all jobs if no job ID provided.")
    def resolve_get_render_status(job_id: str | None = None) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            if job_id:
                jid = ensure_non_empty(job_id, "job_id")
                status = project.GetRenderJobStatus(jid)
                return ok({"job_id": jid, "status": status})
            jobs = project.GetRenderJobList() or []
            statuses = []
            for job in jobs:
                jid = job.get("JobId") if isinstance(job, dict) else str(job)
                status = project.GetRenderJobStatus(jid) if jid else None
                statuses.append({"job_id": jid, "job": job, "status": status})
            return ok({"jobs": statuses, "is_rendering": bool(project.IsRenderingInProgress())})
        except Exception as e:
            return err(e)

    @server.tool(description="Stop current rendering.")
    def resolve_stop_render() -> dict[str, Any]:
        try:
            project = client.get_current_project()
            result = project.StopRendering()
            if result is None:
                # Some APIs return None; check state
                return ok({"stopped": not bool(project.IsRenderingInProgress())})
            return ok({"stopped": bool(result)})
        except Exception as e:
            return err(e)

    @server.tool(description="Delete all render jobs, or a specific render job by ID.")
    def resolve_delete_render_jobs(job_id: str | None = None) -> dict[str, Any]:
        try:
            project = client.get_current_project()
            if job_id:
                jid = ensure_non_empty(job_id, "job_id")
                result = project.DeleteRenderJob(jid)
                if not result:
                    raise ResolveOperationError(f"Failed to delete render job {jid}")
                return ok({"deleted": True, "job_id": jid})
            result = project.DeleteAllRenderJobs()
            if not result:
                raise ResolveOperationError("Failed to delete all render jobs")
            return ok({"deleted_all": bool(result)})
        except Exception as e:
            return err(e)
