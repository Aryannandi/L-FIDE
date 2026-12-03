"""Transcription and silence/cut-list analysis tools.

These tools are independent from a live Resolve connection.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..errors import ResolveValidationError, err, ok
from ..utils import ensure_non_empty


def _ensure_existing_file(file_path: str) -> Path:
    path = Path(ensure_non_empty(file_path, "file_path")).expanduser()
    if not path.exists():
        raise ResolveValidationError(f"File not found: {path}", {"file_path": str(path)})
    if not path.is_file():
        raise ResolveValidationError(f"Path is not a file: {path}", {"file_path": str(path)})
    return path


def _load_whisper_backend() -> tuple[str, Any]:
    """Load faster-whisper or openai-whisper. Returns (backend, module/class)."""
    try:
        from faster_whisper import WhisperModel  # type: ignore

        return "faster-whisper", WhisperModel
    except Exception:
        pass
    try:
        import whisper  # type: ignore

        return "openai-whisper", whisper
    except Exception as exc:
        raise ResolveValidationError(
            "No Whisper backend is installed. Install one with: pip install faster-whisper "
            "(recommended) or pip install openai-whisper. You can also install this package extra: "
            'pip install -e ".[whisper]"',
            {"install": 'pip install faster-whisper', "extra": 'pip install -e ".[whisper]"'},
        ) from exc


def _transcribe_with_faster_whisper(
    WhisperModel: Any, path: Path, model_size: str, language: str | None, word_timestamps: bool
) -> dict[str, Any]:
    model = WhisperModel(model_size)
    segments_iter, info = model.transcribe(
        str(path),
        language=language,
        word_timestamps=word_timestamps,
    )
    segments: list[dict[str, Any]] = []
    for seg in segments_iter:
        item: dict[str, Any] = {
            "start": float(seg.start),
            "end": float(seg.end),
            "text": str(getattr(seg, "text", "")).strip(),
        }
        if word_timestamps:
            words = []
            for w in getattr(seg, "words", []) or []:
                words.append(
                    {
                        "start": float(getattr(w, "start", 0.0)),
                        "end": float(getattr(w, "end", 0.0)),
                        "word": str(getattr(w, "word", "")).strip(),
                        "probability": float(getattr(w, "probability", 0.0)) if getattr(w, "probability", None) is not None else None,
                    }
                )
            item["words"] = words
        segments.append(item)
    return {
        "backend": "faster-whisper",
        "language": getattr(info, "language", language),
        "language_probability": getattr(info, "language_probability", None),
        "duration": getattr(info, "duration", None),
        "segments": segments,
    }


def _transcribe_with_openai_whisper(
    whisper_module: Any, path: Path, model_size: str, language: str | None, word_timestamps: bool
) -> dict[str, Any]:
    model = whisper_module.load_model(model_size)
    # openai-whisper supports word_timestamps in transcribe; older versions may ignore.
    kwargs: dict[str, Any] = {}
    if language:
        kwargs["language"] = language
    if word_timestamps:
        kwargs["word_timestamps"] = True
    result = model.transcribe(str(path), **kwargs)
    segments: list[dict[str, Any]] = []
    for seg in result.get("segments", []) or []:
        item = {
            "start": float(seg.get("start", 0.0)),
            "end": float(seg.get("end", 0.0)),
            "text": str(seg.get("text", "")).strip(),
        }
        if word_timestamps:
            words = []
            for w in seg.get("words", []) or []:
                words.append(
                    {
                        "start": float(w.get("start", 0.0)),
                        "end": float(w.get("end", 0.0)),
                        "word": str(w.get("word", "")).strip(),
                        "probability": float(w.get("probability")) if w.get("probability") is not None else None,
                    }
                )
            item["words"] = words
        segments.append(item)
    return {
        "backend": "openai-whisper",
        "language": result.get("language", language),
        "duration": segments[-1]["end"] if segments else None,
        "segments": segments,
    }


def _ffmpeg_silence_detect(path: Path, min_silence_sec: float, silence_thresh_db: float) -> tuple[list[dict[str, float]], float | None]:
    if not shutil.which("ffmpeg"):
        raise FileNotFoundError("ffmpeg not found")
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-i",
        str(path),
        "-af",
        f"silencedetect=noise={silence_thresh_db}dB:d={min_silence_sec}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    stderr = proc.stderr or ""
    if proc.returncode != 0 and "silencedetect" not in stderr:
        raise RuntimeError(stderr.strip() or "ffmpeg silencedetect failed")

    silence_starts: list[float] = []
    silences: list[dict[str, float]] = []
    duration = None
    for line in stderr.splitlines():
        m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", line)
        if m_dur:
            h, m, s = m_dur.groups()
            duration = int(h) * 3600 + int(m) * 60 + float(s)
        m_start = re.search(r"silence_start:\s*(-?\d+(?:\.\d+)?)", line)
        if m_start:
            silence_starts.append(float(m_start.group(1)))
            continue
        m_end = re.search(r"silence_end:\s*(-?\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(-?\d+(?:\.\d+)?)", line)
        if m_end:
            end = float(m_end.group(1))
            dur = float(m_end.group(2))
            start = silence_starts.pop(0) if silence_starts else max(0.0, end - dur)
            silences.append({"start": max(0.0, start), "end": max(0.0, end), "duration": max(0.0, dur)})
    # If file ends in silence, ffmpeg may emit start without end.
    if silence_starts and duration is not None:
        for start in silence_starts:
            end = duration
            if end > start:
                silences.append({"start": max(0.0, start), "end": max(0.0, end), "duration": max(0.0, end - start)})
    silences.sort(key=lambda x: x["start"])
    return silences, duration


def _probe_duration_seconds(path: Path) -> float | None:
    if not shutil.which("ffprobe"):
        return None
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        return None
    try:
        return float((proc.stdout or "").strip())
    except Exception:
        return None


def _silences_to_keep_ranges(silences: list[dict[str, float]], duration: float) -> list[dict[str, float]]:
    keep: list[dict[str, float]] = []
    cursor = 0.0
    for s in silences:
        start = min(max(0.0, s["start"]), duration)
        end = min(max(0.0, s["end"]), duration)
        if start > cursor:
            keep.append({"start": cursor, "end": start, "duration": start - cursor})
        cursor = max(cursor, end)
    if cursor < duration:
        keep.append({"start": cursor, "end": duration, "duration": duration - cursor})
    return [r for r in keep if r["duration"] > 1e-6]


def _ranges_with_frames(ranges: list[dict[str, float]], fps: float) -> list[dict[str, Any]]:
    out = []
    for r in ranges:
        start_frame = int(math.floor(r["start"] * fps))
        end_frame = int(math.ceil(r["end"] * fps))
        if end_frame <= start_frame:
            end_frame = start_frame + 1
        item = dict(r)
        item["start_frame"] = start_frame
        item["end_frame"] = end_frame
        item["duration_frames"] = end_frame - start_frame
        out.append(item)
    return out


FILLER_WORDS = {
    "um", "uh", "erm", "hmm", "like", "you know", "sort of", "kind of", "basically", "actually", "literally"
}


def _is_filler(text: str) -> bool:
    normalized = re.sub(r"[^a-z\s']", "", text.lower()).strip()
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized in FILLER_WORDS


def register_analysis_tools(server: Any) -> None:
    @server.tool(description="Transcribe audio/video using faster-whisper (preferred) or openai-whisper fallback. Returns segments with start/end/text and optional word timestamps.")
    def transcribe_media(
        file_path: str,
        model_size: str = "base",
        language: str | None = None,
        word_timestamps: bool = True,
    ) -> dict[str, Any]:
        try:
            path = _ensure_existing_file(file_path)
            model_size = ensure_non_empty(model_size, "model_size")
            backend_name, backend = _load_whisper_backend()
            if backend_name == "faster-whisper":
                data = _transcribe_with_faster_whisper(backend, path, model_size, language, bool(word_timestamps))
            else:
                data = _transcribe_with_openai_whisper(backend, path, model_size, language, bool(word_timestamps))
            data["file_path"] = str(path)
            data["model_size"] = model_size
            return ok(data)
        except Exception as e:
            return err(e)

    @server.tool(description="Detect silent gaps in media. Uses ffmpeg silencedetect when available; returns silence ranges and non-silent keep ranges in seconds and frames.")
    def detect_silences(
        file_path: str,
        min_silence_sec: float = 0.6,
        silence_thresh_db: float = -35.0,
        fps: float = 24.0,
    ) -> dict[str, Any]:
        try:
            path = _ensure_existing_file(file_path)
            if not isinstance(min_silence_sec, (int, float)) or min_silence_sec <= 0:
                raise ResolveValidationError("min_silence_sec must be a positive number")
            if not isinstance(silence_thresh_db, (int, float)):
                raise ResolveValidationError("silence_thresh_db must be a number")
            if not isinstance(fps, (int, float)) or fps <= 0:
                raise ResolveValidationError("fps must be a positive number")

            silences: list[dict[str, float]]
            duration = _probe_duration_seconds(path)
            try:
                silences, ff_dur = _ffmpeg_silence_detect(path, float(min_silence_sec), float(silence_thresh_db))
                duration = ff_dur if ff_dur is not None else duration
            except FileNotFoundError as exc:
                raise ResolveValidationError(
                    "ffmpeg is required for detect_silences but was not found on PATH. Install ffmpeg and ensure 'ffmpeg'/'ffprobe' are available.",
                    {"install": "Install ffmpeg and add it to PATH"},
                ) from exc
            except Exception as exc:
                raise ResolveValidationError(f"Silence detection failed: {exc}")

            if duration is None:
                # Fallback duration: end of last silence or last keep unknown; be explicit.
                duration = max((s["end"] for s in silences), default=0.0)

            keep_ranges = _silences_to_keep_ranges(silences, float(duration))
            return ok(
                {
                    "file_path": str(path),
                    "duration_sec": float(duration),
                    "fps": float(fps),
                    "min_silence_sec": float(min_silence_sec),
                    "silence_thresh_db": float(silence_thresh_db),
                    "silences": _ranges_with_frames(silences, float(fps)),
                    "keep_ranges": _ranges_with_frames(keep_ranges, float(fps)),
                }
            )
        except Exception as e:
            return err(e)

    @server.tool(description="Convert transcript segments into clean keep-ranges (in/out frames) for timeline editing. Optionally removes common filler segments.")
    def build_cut_list_from_transcript(
        segments: list[dict[str, Any]],
        fps: float = 24.0,
        padding_sec: float = 0.08,
        remove_fillers: bool = True,
    ) -> dict[str, Any]:
        try:
            if not isinstance(segments, list):
                raise ResolveValidationError("segments must be a list")
            if not isinstance(fps, (int, float)) or fps <= 0:
                raise ResolveValidationError("fps must be a positive number")
            if not isinstance(padding_sec, (int, float)) or padding_sec < 0:
                raise ResolveValidationError("padding_sec must be >= 0")

            cleaned: list[dict[str, Any]] = []
            for i, seg in enumerate(segments):
                if not isinstance(seg, dict):
                    raise ResolveValidationError(f"segments[{i}] must be an object")
                start = seg.get("start")
                end = seg.get("end")
                text = str(seg.get("text", "")).strip()
                if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
                    raise ResolveValidationError(f"segments[{i}] must have numeric start/end")
                if end <= start:
                    continue
                if remove_fillers and text and _is_filler(text):
                    continue
                s = max(0.0, float(start) - float(padding_sec))
                e = max(s, float(end) + float(padding_sec))
                cleaned.append({"start": s, "end": e, "text": text})

            cleaned.sort(key=lambda x: x["start"])
            # Merge overlapping/adjacent ranges.
            merged: list[dict[str, Any]] = []
            for r in cleaned:
                if not merged or r["start"] > merged[-1]["end"] + (1.0 / float(fps)):
                    merged.append({"start": r["start"], "end": r["end"], "texts": [r["text"]] if r["text"] else []})
                else:
                    merged[-1]["end"] = max(merged[-1]["end"], r["end"])
                    if r["text"]:
                        merged[-1]["texts"].append(r["text"])

            keep_ranges = []
            for r in merged:
                start_frame = int(math.floor(r["start"] * float(fps)))
                end_frame = int(math.ceil(r["end"] * float(fps)))
                if end_frame <= start_frame:
                    end_frame = start_frame + 1
                keep_ranges.append(
                    {
                        "start": r["start"],
                        "end": r["end"],
                        "start_frame": start_frame,
                        "end_frame": end_frame,
                        "duration_sec": r["end"] - r["start"],
                        "duration_frames": end_frame - start_frame,
                        "text": " ".join(r["texts"]).strip(),
                    }
                )

            return ok(
                {
                    "fps": float(fps),
                    "padding_sec": float(padding_sec),
                    "remove_fillers": bool(remove_fillers),
                    "segment_count": len(segments),
                    "keep_range_count": len(keep_ranges),
                    "keep_ranges": keep_ranges,
                    "resolve_append_hint": "Use keep_ranges[*].start_frame/end_frame with resolve_append_to_timeline or resolve_insert_into_timeline (start_frame/end_frame) per clip.",
                }
            )
        except Exception as e:
            return err(e)
