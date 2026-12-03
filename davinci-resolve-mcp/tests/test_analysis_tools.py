from __future__ import annotations

from types import SimpleNamespace

from davinci_resolve_mcp.tools.analysis import register_analysis_tools
from tests.helpers import register_and_get_tools


def test_build_cut_list_from_transcript():
    tools = register_and_get_tools(lambda s, c: register_analysis_tools(s), client=None)
    segments = [
        {"start": 0.0, "end": 1.0, "text": "Hello there"},
        {"start": 1.05, "end": 1.2, "text": "um"},
        {"start": 1.3, "end": 2.0, "text": "Welcome"},
    ]
    res = tools["build_cut_list_from_transcript"](segments=segments, fps=30, padding_sec=0.05, remove_fillers=True)
    assert res["ok"] is True
    data = res["data"]
    assert data["keep_range_count"] >= 1
    assert all("start_frame" in r and "end_frame" in r for r in data["keep_ranges"])
    # filler-only segment should be removed from merged text
    assert "um" not in " ".join(r["text"].lower() for r in data["keep_ranges"])


def test_build_cut_list_validation():
    tools = register_and_get_tools(lambda s, c: register_analysis_tools(s), client=None)
    res = tools["build_cut_list_from_transcript"](segments="bad", fps=24)
    assert res["ok"] is False
    assert res["error"]["code"] == "validation_error"


def test_detect_silences_with_mocked_ffmpeg(monkeypatch, tmp_path):
    tools = register_and_get_tools(lambda s, c: register_analysis_tools(s), client=None)
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"fake")

    monkeypatch.setattr("davinci_resolve_mcp.tools.analysis.shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr("davinci_resolve_mcp.tools.analysis._probe_duration_seconds", lambda p: 5.0)

    def fake_run(cmd, capture_output=True, text=True):
        stderr = """[silencedetect @ 0x0] silence_start: 1.0
[silencedetect @ 0x0] silence_end: 2.0 | silence_duration: 1.0
[silencedetect @ 0x0] silence_start: 4.0
[silencedetect @ 0x0] silence_end: 5.0 | silence_duration: 1.0
"""
        return SimpleNamespace(returncode=0, stderr=stderr, stdout="")

    monkeypatch.setattr("davinci_resolve_mcp.tools.analysis.subprocess.run", fake_run)

    res = tools["detect_silences"](file_path=str(media), min_silence_sec=0.5, silence_thresh_db=-35, fps=24)
    assert res["ok"] is True
    data = res["data"]
    assert data["duration_sec"] == 5.0
    assert len(data["silences"]) == 2
    assert len(data["keep_ranges"]) == 2
    assert data["keep_ranges"][0]["start_frame"] == 0
    assert data["keep_ranges"][0]["end_frame"] == 24


def test_detect_silences_missing_ffmpeg(monkeypatch, tmp_path):
    tools = register_and_get_tools(lambda s, c: register_analysis_tools(s), client=None)
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"fake")
    monkeypatch.setattr("davinci_resolve_mcp.tools.analysis.shutil.which", lambda name: None)
    res = tools["detect_silences"](file_path=str(media))
    assert res["ok"] is False
    assert "ffmpeg" in res["error"]["message"].lower()


def test_transcribe_media_missing_backend(monkeypatch, tmp_path):
    tools = register_and_get_tools(lambda s, c: register_analysis_tools(s), client=None)
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"fake")

    real_import = __import__

    def fake_import(name, *args, **kwargs):
        if name in {"faster_whisper", "whisper"}:
            raise ImportError("missing")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    res = tools["transcribe_media"](file_path=str(media))
    assert res["ok"] is False
    assert "pip install faster-whisper" in res["error"]["message"]


def test_transcribe_media_with_mocked_faster_whisper(monkeypatch, tmp_path):
    tools = register_and_get_tools(lambda s, c: register_analysis_tools(s), client=None)
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"fake")

    class FakeWord:
        def __init__(self, start, end, word, probability=0.9):
            self.start = start
            self.end = end
            self.word = word
            self.probability = probability

    class FakeSeg:
        def __init__(self):
            self.start = 0.0
            self.end = 1.0
            self.text = " hello"
            self.words = [FakeWord(0.0, 0.5, "hello")]

    class FakeInfo:
        language = "en"
        language_probability = 0.99
        duration = 1.0

    class FakeWhisperModel:
        def __init__(self, model_size):
            assert model_size == "base"

        def transcribe(self, path, language=None, word_timestamps=True):
            return [FakeSeg()], FakeInfo()

    import sys
    import types

    fake_mod = types.ModuleType("faster_whisper")
    fake_mod.WhisperModel = FakeWhisperModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_mod)

    res = tools["transcribe_media"](file_path=str(media), model_size="base", word_timestamps=True)
    assert res["ok"] is True
    assert res["data"]["backend"] == "faster-whisper"
    assert res["data"]["segments"][0]["text"] == "hello"
    assert res["data"]["segments"][0]["words"][0]["word"] == "hello"
