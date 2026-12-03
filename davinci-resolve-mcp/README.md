# DaVinci Resolve MCP Server

Production-ready [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server for **Blackmagic DaVinci Resolve**. It exposes Resolve scripting operations as MCP tools so any MCP-compatible AI client can control Resolve over stdio.

## Features

- **Python + official MCP SDK**: built with `mcp` (supports FastMCP/MCPServer APIs) and stdio transport.
- **Robust Resolve connection**: auto-detects `DaVinciResolveScript` module paths on Windows/macOS/Linux, supports `RESOLVE_SCRIPT_API` and `RESOLVE_SCRIPT_LIB`, and returns actionable connection errors.
- **Comprehensive tool coverage**:
  - **Project/System**: version/page, list/open/create/save projects, get/set settings, set timeline format.
  - **Media Pool/Bins**: list bins/clips, create bins, import media/folder, move clips, get clip metadata/properties.
  - **Timeline/Editing**: create/list/open timelines, append/insert clips, list items, delete/split/move items (best-effort where API supports), set clip properties, add markers, apply transitions (best-effort).
  - **Audio/Music**: add/delete tracks, place audio clips on tracks, set clip/track volume, mute/solo (where supported).
  - **Fusion/Motion Graphics**: create/get Fusion comp, list/add/delete/connect tools, set tool inputs, apply ResolveFX/OFX (best-effort).
  - **Color**: node count/add, apply LUT, set CDL, reset grade, grab/apply stills (best-effort for gallery APIs).
  - **Delivery/Render**: list presets/formats/codecs, set render settings/format/codec, add/start/monitor/stop/delete render jobs.
  - **Analysis**: Whisper transcription, silence detection, transcript-to-cut-list generation.
- **Built-in editing knowledge**: MCP resources and prompts for editing rules, sound design, Fusion recipes, and auto-edit workflow.
- **Safe responses**: tools return structured `{ok, data|error}` payloads with validation and actionable error codes.
- **Tested without Resolve**: pytest suite uses mocked Resolve objects.

## Requirements

- Python 3.10+
- DaVinci Resolve installed (Studio or free, depending on scripting capability)
- DaVinci Resolve running for live tool calls
- Resolve scripting enabled: **Preferences > System > General > External scripting using** = `Local` (or `Network` if needed)

## Installation

From this directory:

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
# source .venv/bin/activate

pip install -r requirements.txt
# or editable install
pip install -e .
```

For Whisper transcription tools:

```bash
pip install -e ".[whisper]"
# or
pip install faster-whisper
```

`detect_silences` requires `ffmpeg`/`ffprobe` on PATH. `transcribe_media` supports `faster-whisper` (preferred) and falls back to `openai-whisper` if installed.

For development/tests:

```bash
pip install -e ".[dev]"
```

## Environment Variables

The server auto-detects common install paths, but you can override them:

- `RESOLVE_SCRIPT_API` – path to Resolve scripting modules directory containing `DaVinciResolveScript.py`.
- `RESOLVE_SCRIPT_LIB` – path to `fusionscript.dll` (Windows) / `fusionscript.so` (macOS/Linux).

### Default detection paths

**Windows**
- Modules: `C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\Modules`
- Lib: `C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll`

**macOS**
- Modules: `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules`
- Lib: `/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so`

**Linux**
- Modules: `/opt/resolve/Developer/Scripting/Modules`, `~/.local/share/DaVinciResolve/Developer/Scripting/Modules`
- Lib: `/opt/resolve/libs/Fusion/fusionscript.so`

## Running the Server

Stdio transport (default):

```bash
davinci-resolve-mcp
# or
python -m davinci_resolve_mcp.server
```

## MCP Client Configuration

Example MCP client config (generic stdio JSON shape; adapt to your client):

```json
{
  "mcpServers": {
    "davinci-resolve": {
      "command": "python",
      "args": ["-m", "davinci_resolve_mcp.server"],
      "cwd": "C:/Users/aryan/OneDrive/Desktop/dev drive/lfide/davinci-resolve-mcp",
      "env": {
        "RESOLVE_SCRIPT_API": "C:/ProgramData/Blackmagic Design/DaVinci Resolve/Support/Developer/Scripting/Modules",
        "RESOLVE_SCRIPT_LIB": "C:/Program Files/Blackmagic Design/DaVinci Resolve/fusionscript.dll"
      }
    }
  }
}
```

If installed in a venv, point `command` to the venv Python executable.

## Tool Reference

All tools return:

```json
{
  "ok": true,
  "data": { "...": "..." }
}
```

or

```json
{
  "ok": false,
  "error": {
    "code": "validation_error|resolve_connection_error|not_found|operation_failed|...",
    "message": "Actionable message",
    "details": { "...": "..." }
  }
}
```

### Project & System
- `resolve_get_version()` – Resolve version/product/page/project/timeline.
- `resolve_open_page(page)` – switch page (`media`, `cut`, `edit`, `fusion`, `color`, `fairlight`, `deliver`).
- `resolve_list_projects()` – list projects in current folder.
- `resolve_open_project(name)` – open project.
- `resolve_create_project(name)` – create project.
- `resolve_save_project()` – save current project.
- `resolve_get_project_settings(keys=None)` – get all or selected settings.
- `resolve_set_project_setting(key, value)` – set a project setting.
- `resolve_set_project_timeline_format(width=None, height=None, fps=None)` – set timeline resolution/fps.

### Media Pool & Bins
- `resolve_list_media_pool(folder_path=None)` – tree view of bins/clips.
- `resolve_create_bin(name, parent_path=None)` – create bin.
- `resolve_import_media(paths, folder_path=None)` – import files.
- `resolve_import_media_folder(path, folder_path=None)` – import folder.
- `resolve_list_clips(folder_path=None, recursive=False)` – list clips.
- `resolve_get_clip_metadata(clip_name, folder_path=None)` – metadata/properties.
- `resolve_move_clips(clip_names, target_folder_path, source_folder_path=None)` – move clips.

### Timeline & Editing
- `resolve_list_timelines()` – list timelines.
- `resolve_create_timeline(name)` – create empty timeline.
- `resolve_open_timeline(name)` – set current timeline.
- `resolve_get_timeline_info(timeline_name=None)` – timeline info/track counts.
- `resolve_append_to_timeline(clip_name, timeline_name=None, start_frame=None, end_frame=None, track_index=None, media_type=None)` – append clip.
- `resolve_insert_into_timeline(...)` – insert clip with record frame.
- `resolve_list_timeline_items(track_type='video', track_index=1, timeline_name=None)` – list items.
- `resolve_delete_timeline_item(track_type, track_index, item_index, timeline_name=None)` – delete item.
- `resolve_set_timeline_item_property(track_type, track_index, item_index, property_name, value, timeline_name=None)` – set transform/composite/retime properties.
- `resolve_add_timeline_marker(frame_id, color, name, note='', duration=1, custom_data='', timeline_name=None)` – add marker.
- `resolve_split_timeline_item(...)` – best-effort split; returns actionable error if unsupported by scripting API.
- `resolve_move_timeline_item(...)` – best-effort move; returns actionable error if unsupported.
- `resolve_apply_transition(...)` – best-effort transition application.

### Audio & Music
- `resolve_add_audio_track(track_type='audio', timeline_name=None)` – add track.
- `resolve_delete_track(track_type, track_index, timeline_name=None)` – delete track.
- `resolve_place_audio_clip(clip_name, track_index, timeline_name=None, start_frame=None, end_frame=None, record_frame=None)` – place music/SFX/VO.
- `resolve_set_audio_clip_property(track_index, item_index, property_name='Volume', value=0.0, timeline_name=None)` – set clip property.
- `resolve_set_audio_track_volume(track_index, volume, timeline_name=None)` – set track volume (falls back to item volumes if needed).
- `resolve_mute_audio_track(track_index, mute=True, timeline_name=None)` – mute/unmute.
- `resolve_solo_audio_track(track_index, solo=True, timeline_name=None)` – solo/unsolo.

### Fusion / Motion Graphics / VFX
- `resolve_get_or_create_fusion_comp(track_type, track_index, item_index, timeline_name=None)` – get/create comp.
- `resolve_list_fusion_tools(track_type, track_index, item_index, timeline_name=None)` – list nodes.
- `resolve_add_fusion_tool(track_type, track_index, item_index, tool_type, tool_name=None, timeline_name=None)` – add node (TextPlus, Transform, Merge, Background, FastNoise, Blur, Glow, ColorCorrector, etc.).
- `resolve_delete_fusion_tool(..., tool_name, ...)` – delete node.
- `resolve_connect_fusion_tools(..., source_tool_name, target_tool_name, target_input, ...)` – connect node output to input.
- `resolve_set_fusion_tool_input(..., tool_name, input_name, value, ...)` – set input/keyed value.
- `resolve_apply_effect(..., effect_name, ...)` – best-effort ResolveFX/OFX application.

### Color Grading
- `resolve_get_color_node_count(item_index, track_index=1, timeline_name=None)` – node count.
- `resolve_add_color_node(item_index, track_index=1, node_type='serial', timeline_name=None)` – add node.
- `resolve_apply_lut(item_index, lut_path, node_index=1, track_index=1, timeline_name=None)` – apply LUT.
- `resolve_set_cdl(item_index, node_index=1, track_index=1, slope=None, offset=None, power=None, saturation=None, timeline_name=None)` – set CDL/SOP/Sat.
- `resolve_reset_grade(item_index, track_index=1, timeline_name=None)` – reset grade.
- `resolve_grab_still(item_index=None, track_index=1, timeline_name=None)` – grab still.
- `resolve_apply_still(item_index, still_label, album_name=None, track_index=1, timeline_name=None)` – apply gallery still (best-effort).

### Render & Delivery
- `resolve_get_render_presets()` – presets/formats/codecs.
- `resolve_set_render_settings(settings)` – set render settings.
- `resolve_set_render_format_codec(format_name, codec)` – set format/codec.
- `resolve_add_render_job(preset_name=None)` – add render job.
- `resolve_start_render(job_ids=None, is_interactive_mode=False)` – start render.
- `resolve_get_render_status(job_id=None)` – monitor render status.
- `resolve_stop_render()` – stop render.
- `resolve_delete_render_jobs(job_id=None)` – delete one/all jobs.

### Analysis (Whisper & Cut Lists)
- `transcribe_media(file_path, model_size="base", language=None, word_timestamps=True)` – transcribe audio/video with `faster-whisper` (preferred) or `openai-whisper`; returns segments with start/end/text and optional words. If no backend is installed, returns actionable install instructions.
- `detect_silences(file_path, min_silence_sec=0.6, silence_thresh_db=-35.0, fps=24.0)` – detect silent gaps via `ffmpeg` silencedetect; returns silences and keep ranges in seconds/frames.
- `build_cut_list_from_transcript(segments, fps=24.0, padding_sec=0.08, remove_fillers=True)` – convert transcript segments into merged keep ranges (in/out frames) suitable for timeline append/insert.

## MCP Resources & Prompts

### Resources
- `resolve://guides/editing-rules` — Walter Murch's Rule of Six, cut mechanics (J/L cuts, cut on action, audio transients, avoid unresolved blinks/mid-expression cuts, 12-frame minimum), retention/pacing (0-3s hook, pattern interrupts, tension/release), digital punch-ins (15%+ min, 35%+ dramatic, Bezier easing), Rule of Thirds.
- `resolve://guides/sound-design` — gain staging targets (Dialogue -6 to -12 dB, Primary SFX -10 to -16 dB, Music under dialogue -20 to -28 dB, Solo music -8 to -14 dB, Ambience -30 to -42 dB, Master -1.0 dBTP), 3-layer SFX architecture, pre-drop vacuum of silence, anti-repetition.
- `resolve://guides/fusion-vfx` — common Fusion node recipes (Text+, Transform, Merge, Background, Blur, Glow, ColorCorrector) and `MediaIn -> ... -> MediaOut` wiring.

### Prompts
- `auto_edit_video` — guided workflow prompt: transcribe with Whisper, detect silences, apply editing rules, place cuts, add music at -24 dB, add Text+ callouts, and render.

## Development

### Run tests

```bash
pytest
```

Tests are fully mocked and do **not** require DaVinci Resolve to be installed/running.

### Project layout

```text
davinci-resolve-mcp/
├── pyproject.toml
├── requirements.txt
├── README.md
├── src/
│   └── davinci_resolve_mcp/
│       ├── __init__.py
│       ├── errors.py
│       ├── knowledge.py
│       ├── resolve_client.py
│       ├── server.py
│       ├── utils.py
│       └── tools/
│           ├── __init__.py
│           ├── analysis.py
│           ├── audio.py
│           ├── color.py
│           ├── delivery.py
│           ├── fusion.py
│           ├── media.py
│           ├── project.py
│           └── timeline.py
└── tests/
    ├── conftest.py
    ├── helpers.py
    ├── mock_resolve.py
    └── test_*.py
```

## Notes / API Variability

DaVinci Resolve scripting APIs vary across versions. Where an operation is not consistently exposed (e.g., split/move/transition/effect application, some gallery operations), tools attempt common method names and return actionable `operation_failed` errors with attempt details instead of crashing.
