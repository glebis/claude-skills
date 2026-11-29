"""Run: python3 -m pytest audiogram/tests -q"""
import json, pathlib, subprocess, sys, wave
import numpy as np
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import audio, captions, render  # noqa: E402


def test_distribute_covers_clip_in_order_with_punctuation_pause():
    w = captions.distribute("[cheerful] Hi, there friend.", 10.0, 12.0, "A")
    assert [x["text"] for x in w] == ["Hi,", "there", "friend."]          # tags stripped
    assert w[0]["start"] == 10.0 and abs(w[-1]["end"] - 12.0) < 1e-6
    assert all(a["end"] <= b["start"] for a, b in zip(w, w[1:]))
    assert w[1]["start"] - w[0]["end"] > 0.1                                # the comma buys a pause


def test_pages_break_on_speaker_sentence_and_size():
    ws = (captions.distribute("One two three. Four five six seven eight nine ten", 0, 5, "A")
          + captions.distribute("Hello", 5.2, 5.6, "B"))
    pg = captions.pages(ws, max_words=5)
    assert [len(p["words"]) for p in pg] == [3, 5, 2, 1]
    assert pg[-1]["speaker"] == "B"


def test_page_at_prefers_latest_overlapping_page():
    a = {"speaker": "A", "start": 0.0, "end": 2.0, "words": []}
    b = {"speaker": "B", "start": 1.6, "end": 3.0, "words": []}
    assert captions.page_at([a, b], 1.0) is a
    assert captions.page_at([a, b], 1.8) is b
    assert captions.page_at([a, b], 4.0) is None


def test_align_keeps_script_spelling_takes_asr_timing():
    script = captions.distribute("StreamDiffusionTD runs live in TouchDesigner", 0, 3, "A")
    asr = [{"text": "Stream", "start": 0.2, "end": 0.5}, {"text": "diffusion", "start": 0.5, "end": 0.9},
           {"text": "runs", "start": 1.0, "end": 1.2}, {"text": "live", "start": 1.25, "end": 1.5},
           {"text": "in", "start": 1.55, "end": 1.6}, {"text": "touch", "start": 1.7, "end": 2.0},
           {"text": "designer", "start": 2.0, "end": 2.4}]
    out = captions.align(script, asr)
    assert [w["text"] for w in out] == [w["text"] for w in script]
    assert (out[1]["start"], out[3]["end"]) == (1.0, 1.6)                  # matched words snap to ASR


def test_level_mapping_has_dynamics():
    ref = 1.0
    lv = audio.to_level(np.array([10 ** (-11 / 20), 10 ** (-3 / 20), 10 ** (-40 / 20)]), ref)
    assert 0.3 < lv[0] < 0.6 and lv[1] > 0.75 and lv[2] == 0


def test_pretty_name():
    assert audio.pretty_name("A", "daniel") == "Daniel"
    assert audio.pretty_name("B", "t6lBrEl93uCiLR1Lgm8v") == "Voice B"


def _tone(path, secs=3.0, sr=22050, gaps=((1.0, 1.5),)):
    t = np.arange(int(secs * sr)) / sr
    x = 0.3 * np.sin(2 * np.pi * 220 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))
    for a, b in gaps:
        x[int(a * sr):int(b * sr)] = 0
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((x * 32767).astype(np.int16).tobytes())


@pytest.fixture
def episode(tmp_path):
    """A minimal podcast-briefing episode folder: 2 voices, stems, timeline, voice texts."""
    (tmp_path / "stems").mkdir(); (tmp_path / "voice").mkdir()
    _tone(tmp_path / "stems/A.wav", gaps=((1.6, 3.0),)); _tone(tmp_path / "stems/B.wav", gaps=((0, 1.4),))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp_path / "stems/A.wav", tmp_path / "episode.mp3"], check=True)
    (tmp_path / "voice/01_A.txt").write_text("Hello and welcome.\n")
    (tmp_path / "voice/02_B.txt").write_text("[excited] Thanks!\n")
    (tmp_path / "script.md").write_text("---\ntitle: Test show\n---\n")
    (tmp_path / "manifest.json").write_text(json.dumps({
        "segments": [{"file": "01_A.wav", "speaker": "A", "voice": "daniel"},
                     {"file": "02_B.wav", "speaker": "B", "voice": "autumn"}],
        "stems": {"A": "stems/A.wav", "B": "stems/B.wav"},
        "timeline": [{"name": "01_A", "start": 0.0, "end": 1.5, "track": "A"},
                     {"name": "02_B", "start": 1.5, "end": 3.0, "track": "B"}]}))
    return tmp_path


def test_episode_source_and_words(episode):
    src = audio.load_source(episode)
    assert [t["name"] for t in src["tracks"]] == ["Daniel", "Autumn"] and src["title"] == "Test show"
    ws = captions.words_from_manifest(src["manifest"], episode)
    assert [w["text"] for w in ws] == ["Hello", "and", "welcome.", "Thanks!"]


@pytest.mark.parametrize("fmt", list(render.FORMATS))
def test_frames_render_in_every_format(episode, fmt):
    src = audio.load_source(episode)
    sc = render.Scene(src, audio.levels(src["tracks"], render.HOP),
                      captions.words_from_manifest(src["manifest"], episode), fmt=fmt, title="T")
    im = sc.frame(0.7)
    assert im.size == render.FORMATS[fmt]["size"]
    px = np.asarray(im)
    assert px.std() > 5                                    # something was drawn over the gradient


def test_encode_short_clip(episode, tmp_path):
    src = audio.load_source(episode)
    sc = render.Scene(src, audio.levels(src["tracks"], render.HOP), [], fmt="1x1", show_captions=False)
    out = render.encode(sc, src["audio"], tmp_path / "o.mp4", fps=10, start=0.5, end=2.5, jobs=1)
    d = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                       "-of", "csv=p=0", str(out)]))
    assert abs(d - 2.0) < 0.15


@pytest.mark.parametrize("fmt", list(render.FORMATS))
@pytest.mark.parametrize("overview", [False, True])
@pytest.mark.parametrize("captions", [False, True])
@pytest.mark.parametrize("lanes", [1, 2, 3])
def test_layout_stays_inside_safe_box(fmt, overview, captions, lanes):
    L = render.layout(fmt, lanes, title_lines=2, captions=captions, overview=overview)
    x0, y0, x1, y1 = L["safe_box"]
    assert x0 <= L["x0"] and L["x1"] <= x1                                  # incl. the right-hand button rail
    tops = [L["title_y"], L["lanes"][0][1]] + ([L["eyebrow_y"]] if "eyebrow_y" in L else [])
    assert min(tops) >= y0
    assert L["time_y"] + L["small_px"] <= y1                                  # timer clears the bottom UI
    assert L["lane_h"] >= 120                                                 # lanes stay readable
    if captions:
        assert L["lanes"][-1][1] + L["lane_h"] <= L["cap"][0]
    if overview:
        assert (L["cap"][1] if captions else L["lanes"][-1][1] + L["lane_h"]) <= L["ov"][0] < L["ov"][1] < L["time_y"]


def test_safe_off_uses_more_of_the_frame():
    on, off = render.layout("9x16", 2), render.layout("9x16", 2, safe=False)
    assert off["w"] > on["w"] and off["lane_h"] > on["lane_h"]


def test_overview_reveals_progress(episode):
    src = audio.load_source(episode)
    sc = render.Scene(src, audio.levels(src["tracks"], render.HOP), [], fmt="9x16", overview=True,
                      show_captions=False)
    y0, y1 = sc.L["ov"]
    strip = lambda t: np.asarray(sc.frame(t))[y0:y1, sc.margin:sc.margin + sc.lane_w].astype(int).sum()
    assert strip(2.5) > strip(0.2)                                            # more of it bright later on
