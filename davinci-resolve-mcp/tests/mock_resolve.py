"""Mock DaVinci Resolve scripting objects for unit tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class MockTool:
    def __init__(self, name: str, reg_id: str):
        self.Name = name
        self.attrs = {"TOOLS_Name": name, "TOOLS_RegID": reg_id}
        self.inputs: dict[str, Any] = {}

    def GetAttrs(self):
        return dict(self.attrs)

    def SetAttrs(self, attrs):
        self.attrs.update(attrs)
        if "TOOLS_Name" in attrs:
            self.Name = attrs["TOOLS_Name"]

    def __setitem__(self, key, value):
        self.inputs[key] = value

    def __getitem__(self, key):
        return self.inputs[key]

    def SetInput(self, key, value):
        self.inputs[key] = value

    def Delete(self):
        self.attrs["deleted"] = True


class MockComp:
    def __init__(self, name="Comp1"):
        self.attrs = {"COMPS_Name": name}
        self.tools: dict[str, MockTool] = {}
        self._counter = 0

    def GetAttrs(self):
        return dict(self.attrs)

    def GetToolList(self, selected=False):
        return dict(self.tools)

    def AddTool(self, reg_id, *args):
        self._counter += 1
        name = f"{reg_id}{self._counter}"
        tool = MockTool(name, reg_id)
        self.tools[name] = tool
        return tool

    def FindTool(self, name):
        return self.tools.get(name)


class MockTimelineItem:
    def __init__(self, name: str, start=0, end=10, duration=10):
        self._name = name
        self.properties = {
            "Pan": 0.0,
            "Tilt": 0.0,
            "ZoomX": 1.0,
            "ZoomY": 1.0,
            "RotationAngle": 0.0,
            "Opacity": 100.0,
        }
        self._start = start
        self._end = end
        self._duration = duration
        self._comp: MockComp | None = None
        self.luts: dict[int, str] = {}
        self.cdl: dict[str, Any] | None = None
        self.added_nodes: list[str] = []
        self.takes: list[tuple[str, str]] = []

    def GetName(self):
        return self._name

    def GetDuration(self):
        return self._duration

    def GetStart(self):
        return self._start

    def GetEnd(self):
        return self._end

    def GetLeftOffset(self):
        return 0

    def GetRightOffset(self):
        return 0

    def GetProperty(self, name=None):
        if name is None:
            return dict(self.properties)
        return self.properties.get(name)

    def SetProperty(self, name, value):
        self.properties[name] = value
        return True

    def AddFusionComp(self):
        if not self._comp:
            self._comp = MockComp()
        return self._comp

    def GetFusionComp(self):
        return self._comp

    def AddTake(self, name, kind):
        self.takes.append((name, kind))
        return True

    def GetNumNodes(self):
        return len(self.added_nodes)

    def AddNode(self, node_type):
        self.added_nodes.append(node_type)
        return True

    def SetLUT(self, node_index, lut_path):
        self.luts[node_index] = lut_path
        return True

    def SetCDL(self, cdl_map):
        self.cdl = cdl_map
        return True

    def ResetAllNodeColors(self):
        self.added_nodes.clear()
        self.luts.clear()
        self.cdl = None
        return True


class MockTimeline:
    def __init__(self, name: str):
        self._name = name
        self.tracks = {"video": {1: []}, "audio": {1: []}, "subtitle": {1: []}}
        self.markers = []
        self.settings = {"timelineFrameRate": "24", "timelineResolutionWidth": "1920", "timelineResolutionHeight": "1080"}

    def GetName(self):
        return self._name

    def GetTrackCount(self, track_type):
        return len(self.tracks.get(track_type, {}))

    def GetItemListInTrack(self, track_type, index):
        return list(self.tracks.get(track_type, {}).get(index, []))

    def AddTrack(self, track_type):
        tt = self.tracks.setdefault(track_type, {})
        tt[len(tt) + 1] = []
        return True

    def DeleteTrack(self, track_type, index):
        if index in self.tracks.get(track_type, {}):
            del self.tracks[track_type][index]
            return True
        return False

    def AddMarker(self, frame, color, name, note, duration, custom):
        self.markers.append({"frame": frame, "color": color, "name": name, "note": note, "duration": duration, "custom": custom})
        return True

    def DeleteClips(self, clips, ripple=False):
        deleted = False
        for tt in self.tracks.values():
            for idx, items in tt.items():
                before = len(items)
                tt[idx] = [i for i in items if i not in clips]
                deleted = deleted or len(tt[idx]) != before
        return deleted

    def GetSetting(self, key=None):
        if key is None:
            return dict(self.settings)
        return self.settings.get(key)

    def GetStartFrame(self):
        return 0

    def GetEndFrame(self):
        return 1000


class MockFolder:
    def __init__(self, name: str):
        self._name = name
        self.clips: list[MockClip] = []
        self.subfolders: list[MockFolder] = []

    def GetName(self):
        return self._name

    def GetClipList(self):
        return list(self.clips)

    def GetSubFolderList(self):
        return list(self.subfolders)

    def AddSubFolder(self, name):
        f = MockFolder(name)
        self.subfolders.append(f)
        return f


class MockClip:
    def __init__(self, name: str, clip_type="Video"):
        self._name = name
        self._props = {"Clip Name": name, "Type": clip_type}
        self._metadata = {"Scene": "1"}

    def GetName(self):
        return self._name

    def GetClipProperty(self, name=None):
        if name is None:
            return dict(self._props)
        return self._props.get(name)

    def GetMetadata(self):
        return dict(self._metadata)


class MockMediaPool:
    def __init__(self):
        self.root = MockFolder("Master")
        self.current = self.root
        self.timelines: list[MockTimeline] = []
        self.imported: list[list[str]] = []

    def GetRootFolder(self):
        return self.root

    def SetCurrentFolder(self, folder):
        self.current = folder
        return True

    def AddSubFolder(self, parent, name):
        return parent.AddSubFolder(name)

    def ImportMedia(self, paths):
        clips = [MockClip(Path(p).name) for p in paths]
        self.current.clips.extend(clips)
        self.imported.append(list(paths))
        return clips

    def MoveClips(self, clips, target):
        # remove from anywhere
        def remove(folder):
            folder.clips = [c for c in folder.clips if c not in clips]
            for s in folder.subfolders:
                remove(s)
        remove(self.root)
        target.clips.extend(clips)
        return True

    def CreateEmptyTimeline(self, name):
        tl = MockTimeline(name)
        self.timelines.append(tl)
        return tl

    def AppendToTimeline(self, items):
        # accept clip or dict with mediaPoolItem
        created = []
        for item in items:
            clip = item["mediaPoolItem"] if isinstance(item, dict) else item
            track_type = "audio" if isinstance(item, dict) and item.get("mediaType") == 2 else "video"
            track_index = item.get("trackIndex", 1) if isinstance(item, dict) else 1
            tl_item = MockTimelineItem(clip.GetName())
            self._last_timeline().tracks.setdefault(track_type, {}).setdefault(track_index, []).append(tl_item)
            created.append(tl_item)
        return created

    def InsertIntoTimeline(self, items):
        return self.AppendToTimeline(items)

    def _last_timeline(self):
        if not self.timelines:
            self.timelines.append(MockTimeline("Timeline 1"))
        return self.timelines[-1]


class MockProject:
    def __init__(self, name="TestProject"):
        self._name = name
        self.settings = {"timelineFrameRate": "24", "timelineResolutionWidth": "1920", "timelineResolutionHeight": "1080"}
        self.media_pool = MockMediaPool()
        self.current_timeline: MockTimeline | None = None
        self.saved = False
        self.render_settings = {}
        self.render_jobs = []
        self.rendering = False
        self.gallery = MockGallery()

    def GetName(self):
        return self._name

    def GetMediaPool(self):
        return self.media_pool

    def GetTimelineCount(self):
        return len(self.media_pool.timelines)

    def GetTimelineByIndex(self, idx):
        if 1 <= idx <= len(self.media_pool.timelines):
            return self.media_pool.timelines[idx - 1]
        return None

    def GetCurrentTimeline(self):
        return self.current_timeline

    def SetCurrentTimeline(self, tl):
        self.current_timeline = tl
        return True

    def GetSetting(self, key=None):
        if key is None:
            return dict(self.settings)
        return self.settings.get(key)

    def SetSetting(self, key, value):
        self.settings[key] = str(value)
        return True

    def SaveProject(self):
        self.saved = True
        return True

    def GetRenderPresetList(self):
        return ["YouTube 1080p", "H.264 Master"]

    def GetRenderFormats(self):
        return {"mp4": "MP4"}

    def GetRenderCodecs(self):
        return {"H264": "H.264"}

    def SetRenderSettings(self, settings):
        self.render_settings.update(settings)
        return True

    def GetRenderSettings(self):
        return dict(self.render_settings)

    def SetCurrentRenderFormatAndCodec(self, fmt, codec):
        self.render_settings["format"] = fmt
        self.render_settings["codec"] = codec
        return True

    def LoadRenderPreset(self, name):
        self.render_settings["preset"] = name
        return True

    def AddRenderJob(self):
        job_id = f"job-{len(self.render_jobs)+1}"
        self.render_jobs.append({"JobId": job_id})
        return job_id

    def StartRendering(self, *args, **kwargs):
        self.rendering = True
        return True

    def IsRenderingInProgress(self):
        return self.rendering

    def GetRenderJobStatus(self, job_id):
        return {"JobId": job_id, "CompletionPercentage": 100}

    def GetRenderJobList(self):
        return list(self.render_jobs)

    def StopRendering(self):
        self.rendering = False
        return True

    def DeleteRenderJob(self, job_id):
        before = len(self.render_jobs)
        self.render_jobs = [j for j in self.render_jobs if j["JobId"] != job_id]
        return len(self.render_jobs) != before

    def DeleteAllRenderJobs(self):
        self.render_jobs.clear()
        return True

    def GetGallery(self):
        return self.gallery


class MockGallery:
    def GetGalleryStillAlbums(self):
        return []


class MockProjectManager:
    def __init__(self, project: MockProject):
        self.project = project
        self.projects = [project.GetName()]
        self.current = project

    def GetProjectListInCurrentFolder(self):
        return list(self.projects)

    def GetCurrentProject(self):
        return self.current

    def LoadProject(self, name):
        if name in self.projects:
            self.current = self.project if self.project.GetName() == name else MockProject(name)
            return self.current
        return None

    def CreateProject(self, name):
        if name in self.projects:
            return None
        self.projects.append(name)
        self.current = MockProject(name)
        self.project = self.current
        return self.current


class MockResolve:
    def __init__(self, project: MockProject | None = None):
        self.project = project or MockProject()
        self.pm = MockProjectManager(self.project)
        self.page = "edit"

    def GetProductName(self):
        return "DaVinci Resolve"

    def GetVersion(self):
        return [19, 0, 0, "b1"]

    def GetVersionString(self):
        return "19.0.0b1"

    def GetProjectManager(self):
        return self.pm

    def GetCurrentPage(self):
        return self.page

    def OpenPage(self, page):
        self.page = page
        return True

    def Fusion(self):
        return object()


class FakeBmd:
    """Fake DaVinciResolveScript module exposing scriptapp()."""

    def __init__(self, resolve=None):
        self._resolve = resolve

    def scriptapp(self, name):
        assert name == "Resolve"
        return self._resolve


from pathlib import Path  # noqa: E402
