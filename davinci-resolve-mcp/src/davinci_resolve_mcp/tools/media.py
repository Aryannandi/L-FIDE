"""Media pool and bin tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import ResolveNotFoundError, ResolveOperationError, ResolveValidationError, err, ok
from ..resolve_client import ResolveClient
from ..utils import clip_info, ensure_non_empty, find_by_name


def _walk_folders(folder: Any, path_prefix: str = "") -> list[dict[str, Any]]:
    name = folder.GetName() if hasattr(folder, "GetName") else "Master"
    current_path = f"{path_prefix}/{name}" if path_prefix else name
    clips = folder.GetClipList() or [] if hasattr(folder, "GetClipList") else []
    children = folder.GetSubFolderList() or [] if hasattr(folder, "GetSubFolderList") else []
    node = {
        "name": name,
        "path": current_path,
        "clip_count": len(clips),
        "clips": [clip_info(c) for c in clips],
        "children": [_walk_folders(child, current_path) for child in children],
    }
    # flatten children to list of dicts
    node["children"] = [c for c in node["children"]]
    return node  # type: ignore[return-value]


def _find_folder_by_path(root: Any, folder_path: str | None) -> Any:
    if not folder_path or folder_path.strip() in ("", "/", "Master"):
        return root
    parts = [p for p in folder_path.replace("\\", "/").split("/") if p and p != "Master"]
    current = root
    for part in parts:
        subs = current.GetSubFolderList() or []
        match = None
        for sub in subs:
            if sub.GetName() == part:
                match = sub
                break
        if match is None:
            raise ResolveNotFoundError(f"Folder not found: {folder_path}", {"folder_path": folder_path, "missing": part})
        current = match
    return current


def _collect_clips(folder: Any) -> list[Any]:
    clips = list(folder.GetClipList() or [])
    for sub in folder.GetSubFolderList() or []:
        clips.extend(_collect_clips(sub))
    return clips


def register_media_tools(server: Any, client: ResolveClient) -> None:
    @server.tool(description="List media pool folders/bins and clips as a tree.")
    def resolve_list_media_pool(folder_path: str | None = None) -> dict[str, Any]:
        try:
            media_pool = client.get_media_pool()
            root = media_pool.GetRootFolder()
            folder = _find_folder_by_path(root, folder_path)
            return ok({"root": _walk_folders(folder)})
        except Exception as e:
            return err(e)

    @server.tool(description="Create a media pool bin/folder under the root or a specified parent folder path.")
    def resolve_create_bin(name: str, parent_path: str | None = None) -> dict[str, Any]:
        try:
            media_pool = client.get_media_pool()
            root = media_pool.GetRootFolder()
            parent = _find_folder_by_path(root, parent_path)
            bin_name = ensure_non_empty(name, "name")
            folder = media_pool.AddSubFolder(parent, bin_name)
            if not folder:
                raise ResolveOperationError(f"Failed to create bin '{bin_name}'", {"name": bin_name, "parent_path": parent_path})
            return ok({"name": folder.GetName(), "created": True})
        except Exception as e:
            return err(e)

    @server.tool(description="Import media files into the media pool, optionally into a target bin path.")
    def resolve_import_media(paths: list[str], folder_path: str | None = None) -> dict[str, Any]:
        try:
            if not paths or not isinstance(paths, list):
                raise ResolveValidationError("paths must be a non-empty list of file paths")
            norm_paths = [str(Path(p).expanduser()) for p in paths]
            invalid = [p for p in norm_paths if not p.strip()]
            if invalid:
                raise ResolveValidationError("paths must contain non-empty strings")
            media_pool = client.get_media_pool()
            root = media_pool.GetRootFolder()
            target = _find_folder_by_path(root, folder_path)
            # Move current folder if supported; not all APIs need it.
            if hasattr(media_pool, "SetCurrentFolder"):
                media_pool.SetCurrentFolder(target)
            clips = media_pool.ImportMedia(norm_paths)
            clips = clips or []
            return ok(
                {
                    "imported_count": len(clips),
                    "clips": [clip_info(c) for c in clips],
                    "folder_path": folder_path or "Master",
                }
            )
        except Exception as e:
            return err(e)

    @server.tool(description="Import a folder of media into the media pool.")
    def resolve_import_media_folder(path: str, folder_path: str | None = None) -> dict[str, Any]:
        try:
            folder_to_import = str(Path(ensure_non_empty(path, "path")).expanduser())
            media_pool = client.get_media_pool()
            root = media_pool.GetRootFolder()
            target = _find_folder_by_path(root, folder_path)
            if hasattr(media_pool, "SetCurrentFolder"):
                media_pool.SetCurrentFolder(target)
            # Resolve scripting has ImportMedia or ImportFolder in some versions; handle both.
            clips = []
            if hasattr(media_pool, "ImportFolderFromFile"):
                result = media_pool.ImportFolderFromFile(folder_to_import)
                # may return folder/clip; normalize
                if isinstance(result, list):
                    clips = result
                elif result is not None:
                    clips = [result]
            else:
                clips = media_pool.ImportMedia([folder_to_import]) or []
            return ok({"path": folder_to_import, "imported_count": len(clips), "clips": [clip_info(c) for c in clips]})
        except Exception as e:
            return err(e)

    @server.tool(description="List clips in a media pool folder path.")
    def resolve_list_clips(folder_path: str | None = None, recursive: bool = False) -> dict[str, Any]:
        try:
            media_pool = client.get_media_pool()
            root = media_pool.GetRootFolder()
            folder = _find_folder_by_path(root, folder_path)
            clips = _collect_clips(folder) if recursive else list(folder.GetClipList() or [])
            return ok({"folder_path": folder_path or "Master", "count": len(clips), "clips": [clip_info(c) for c in clips]})
        except Exception as e:
            return err(e)

    @server.tool(description="Get metadata/properties for a clip by name in a folder.")
    def resolve_get_clip_metadata(clip_name: str, folder_path: str | None = None) -> dict[str, Any]:
        try:
            media_pool = client.get_media_pool()
            root = media_pool.GetRootFolder()
            folder = _find_folder_by_path(root, folder_path)
            clips = _collect_clips(folder)
            clip = find_by_name(clips, clip_name, "Clip")
            metadata = {}
            if hasattr(clip, "GetMetadata"):
                metadata = clip.GetMetadata() or {}
            props = {}
            if hasattr(clip, "GetClipProperty"):
                props = clip.GetClipProperty() or {}
            return ok({"clip": clip.GetName(), "metadata": metadata, "properties": props})
        except Exception as e:
            return err(e)

    @server.tool(description="Move clips by name to a target media pool folder path.")
    def resolve_move_clips(clip_names: list[str], target_folder_path: str, source_folder_path: str | None = None) -> dict[str, Any]:
        try:
            if not clip_names:
                raise ResolveValidationError("clip_names must be a non-empty list")
            media_pool = client.get_media_pool()
            root = media_pool.GetRootFolder()
            source = _find_folder_by_path(root, source_folder_path)
            target = _find_folder_by_path(root, target_folder_path)
            source_clips = _collect_clips(source)
            to_move = []
            for name in clip_names:
                to_move.append(find_by_name(source_clips, name, "Clip"))
            result = media_pool.MoveClips(to_move, target)
            if not result:
                raise ResolveOperationError("Failed to move clips", {"clips": clip_names, "target": target_folder_path})
            return ok({"moved": [c.GetName() for c in to_move], "target_folder_path": target_folder_path, "result": bool(result)})
        except Exception as e:
            return err(e)
