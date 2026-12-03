"""Built-in editing knowledge resources and prompts for the Resolve MCP server."""

from __future__ import annotations

from typing import Any


EDITING_RULES = """# DaVinci Resolve Editing Rules

## Walter Murch's Rule of Six (priority order)
1. **Emotion (51%)** — Does the cut preserve/advance the emotional truth?
2. **Story (23%)** — Does it move the story forward clearly?
3. **Rhythm (10%)** — Is the cut at a rhythmically interesting/right moment?
4. **Eye-trace (7%)** — Does it respect where the audience is looking in frame?
5. **Two-dimensional plane (5%)** — Does it respect screen direction/planarity?
6. **Three-dimensional space (4%)** — Does it maintain spatial continuity?

## Cut Mechanics
- **J-cut**: Next clip's audio leads before video cut; smooths dialogue/context transitions.
- **L-cut**: Current clip's audio continues over next video; preserves reaction/flow.
- **Cut on action**: Cut during movement to hide the edit and maintain momentum.
- **Audio transients**: Align cuts to beats, breaths, consonants, door hits, or impacts when rhythm matters.
- **Avoid unresolved blinks/mid-expression cuts**: Don't cut on awkward blinks, half-formed words, or unstable facial expressions unless intentional.
- **12-frame minimum**: Avoid cuts shorter than ~12 frames unless intentionally stylized; very short cuts can feel like errors.

## Retention / Pacing
- **0-3s hook**: Establish stakes, motion, curiosity, or value immediately.
- **Pattern interrupts**: Every few seconds, change framing, angle, graphic, B-roll, SFX, or pacing to reset attention.
- **Tension/release wave**: Alternate density and breathing room; silence or slower pacing makes impact land.

## Digital Punch-ins
- **15%+ minimum**: Small punch-ins should be at least ~15% to feel intentional.
- **35%+ dramatic**: Use ~35%+ for emphasis/reaction beats.
- **Bezier easing**: Animate scale/position with smooth Bezier curves; avoid linear robotic moves unless stylistic.

## Composition
- **Rule of Thirds**: Place key subjects/eyes on thirds intersections; use grid/guides for reframing punch-ins.
"""

SOUND_DESIGN = """# Sound Design Guide

## Gain Staging Targets (approximate)
- **Dialogue**: -6 to -12 dB (intelligible, consistent)
- **Primary SFX**: -10 to -16 dB (support action, don't mask dialogue)
- **Music under dialogue**: -20 to -28 dB (bed, duck during speech)
- **Solo music**: -8 to -14 dB (featured moments only)
- **Ambience**: -30 to -42 dB (subtle room/tone bed)
- **Master peak**: -1.0 dBTP (avoid clipping/inter-sample peaks)

## 3-Layer SFX Architecture
1. **Atmosphere** — room tone, environment bed, air/noise floor consistency.
2. **Foley** — movement, cloth, footsteps, object handling; sync tightly to picture.
3. **Designed** — impacts, whooshes, risers, hits, UI accents; use sparingly for emphasis.

## Techniques
- **Pre-drop vacuum of silence**: Briefly reduce elements before a major hit/drop to increase perceived impact.
- **Anti-repetition**: Vary SFX takes, pitch, timing, and gain; avoid repeating identical hits in close proximity.
- **Ducking**: Sidechain/automate music under dialogue and key SFX.
- **Transitions**: Use J/L cuts, room tone bridges, and subtle risers/whooshes only when motivated.
"""

FUSION_VFX = """# Fusion VFX Recipes (DaVinci Resolve)

## Node Flow Basics
- **MediaIn -> ... -> MediaOut**: All Fusion comps start at MediaIn and must flow to MediaOut to appear in timeline.
- Use **Merge** nodes to composite foreground over background: foreground into yellow/green input as appropriate, background into orange input; Merge output to next node/MediaOut.
- Inspector/inputs are animatable; set keyframes on tool inputs for motion graphics.

## Common Nodes
- **Text+**: Titles/callouts. Key inputs: StyledText, Font, Size, Center, Layout/Transform, Shading/Outline. Animate Write On, Tracking, or Center for motion.
- **Transform**: Position/scale/rotation/pivot. Use for punch-ins, lower-third moves, shake. Prefer Bezier/Spline easing.
- **Merge**: Composite layers. Controls center/size/blend/apply mode. Wire BG -> Merge.Background, FG -> Merge.Foreground.
- **Background**: Solid/gradient/color source. Feed into Merge or effects.
- **Blur**: Gaussian/Box/etc. blur for depth, defocus, glows, background softening.
- **Glow**: Add highlight bloom. Control threshold/gain/size; avoid clipping highlights.
- **ColorCorrector**: Basic color adjustments in Fusion. Useful for isolated comp elements.

## Example: Animated Callout
1. `MediaIn` -> `Merge` -> `MediaOut`
2. `Text+` (StyledText/callout) -> `Transform` (animate position/scale with Bezier) -> `Merge.Foreground`
3. Optional `Background` or shape mask for label plate -> `Merge.Foreground`/masking chain.
4. Add slight `DropShadow`/`Glow` sparingly for readability.

## Example: Simple Punch-in
1. `MediaIn` -> `Transform` -> `MediaOut`
2. Keyframe Transform Size/Center at cut point: 1.0 -> 1.15+ (minimum intentional) or 1.35+ (dramatic).
3. Ease keyframes with Bezier/spline; keep subject on Rule of Thirds.
"""

AUTO_EDIT_PROMPT = """You are an expert DaVinci Resolve video editor assistant using MCP tools.

## Goal
Auto-edit a source video into a clean, paced cut with basic sound design and callouts.

## Inputs
- Source media path: {media_path}
- Target timeline/project context: {project_context}
- Style/intent: {style}

## Workflow
1. **Inspect & prepare**
   - Call `resolve_get_version` and ensure project/timeline context is ready. Create/open project/timeline if needed.
   - Import media with `resolve_import_media` if not already in pool.

2. **Transcribe & analyze**
   - Call `transcribe_media(file_path=..., word_timestamps=true)`.
   - Call `detect_silences(file_path=..., min_silence_sec=0.6, silence_thresh_db=-35)`.
   - Call `build_cut_list_from_transcript(segments=..., fps=<project fps>, padding_sec=0.08, remove_fillers=true)`.

3. **Apply editing rules (resolve://guides/editing-rules)**
   - Prioritize emotion/story over strict continuity. Keep hook strong in first 0-3s.
   - Remove dead air/fillers; preserve natural rhythm. Avoid cuts <12 frames unless intentional.
   - Use J/L cuts and cut-on-action where appropriate. Avoid mid-blink/awkward expression cuts.

4. **Edit timeline**
   - For each keep range, append/insert source clip segments using `resolve_append_to_timeline`/`resolve_insert_into_timeline` with start/end frames.
   - Add markers for key beats. Use punch-ins only when intentional (>=15%, dramatic >=35%).

5. **Sound design (resolve://guides/sound-design)**
   - Place music/SFX on audio tracks with `resolve_place_audio_clip`.
   - Set levels: Dialogue -6 to -12 dB, Music under dialogue -20 to -28 dB, Solo music -8 to -14 dB, Primary SFX -10 to -16 dB, Ambience -30 to -42 dB, Master <= -1.0 dBTP.
   - Add pre-drop silence where impactful; avoid repetitive SFX.

6. **Graphics/Fusion (resolve://guides/fusion-vfx)**
   - For callouts, create Fusion comp and add `Text+` + `Transform` + `Merge` as needed.
   - Wire `MediaIn -> ... -> MediaOut`. Animate with Bezier easing.

7. **Color & delivery**
   - Apply basic grade/LUT/CDL if requested.
   - Configure render settings and add/start render job.

## Output
Return a concise edit report: timeline name, keep ranges used, cuts made, audio levels applied, graphics added, render job status, and any API limitations encountered.
"""


def register_knowledge(server: Any) -> None:
    """Register built-in MCP resources and prompts."""

    @server.resource(
        "resolve://guides/editing-rules",
        name="editing-rules",
        title="DaVinci Resolve Editing Rules",
        description="Walter Murch Rule of Six, cut mechanics, pacing, punch-ins, composition.",
        mime_type="text/markdown",
    )
    def editing_rules_resource() -> str:
        return EDITING_RULES

    @server.resource(
        "resolve://guides/sound-design",
        name="sound-design",
        title="Sound Design Guide",
        description="Gain staging targets, 3-layer SFX architecture, silence and anti-repetition.",
        mime_type="text/markdown",
    )
    def sound_design_resource() -> str:
        return SOUND_DESIGN

    @server.resource(
        "resolve://guides/fusion-vfx",
        name="fusion-vfx",
        title="Fusion VFX Recipes",
        description="Common Fusion node recipes and MediaIn->MediaOut wiring.",
        mime_type="text/markdown",
    )
    def fusion_vfx_resource() -> str:
        return FUSION_VFX

    @server.prompt(
        name="auto_edit_video",
        title="Auto Edit Video",
        description="Guided workflow to transcribe, detect silences, cut, add music/callouts, and render in DaVinci Resolve.",
    )
    def auto_edit_video_prompt(
        media_path: str = "<path/to/media>",
        project_context: str = "current project/timeline",
        style: str = "clear, punchy, professional",
    ) -> str:
        return AUTO_EDIT_PROMPT.format(media_path=media_path, project_context=project_context, style=style)
