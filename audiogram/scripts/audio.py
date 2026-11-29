"""Audio side: load tracks, turn them into per-bar levels for drawing."""
import json, pathlib, re, subprocess
import numpy as np

SR = 22050


def load_mono(path, sr=SR):
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-ac", "1", "-ar", str(sr),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def duration(path):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                          "-of", "csv=p=0", str(path)]))


def envelope(x, sr, hop):
    """RMS per `hop` seconds (one value per waveform bar)."""
    n = max(1, int(round(sr * hop)))
    pad = (-len(x)) % n
    frames = np.pad(x, (0, pad)).reshape(-1, n)
    return np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1))


def reference(envs):
    """One loudness reference for all voices, so a quiet voice also *looks* quieter."""
    voiced = np.concatenate([e[e > 1e-4] for e in envs]) if envs else np.array([])
    return float(np.percentile(voiced, 98)) if voiced.size else 1.0


def to_level(rms, ref, floor_db=-30.0, curve=1.8):
    """RMS -> 0..1 bar height on a dB scale; `curve` > 1 keeps quiet passages low and peaks lively.
    Tuned on TTS speech: voiced bars sit ~3–30 dB under the 98th percentile, median ~11 dB, which this maps
    to roughly 20 / 45 / 80 % (25th / 50th / 90th percentile) — visible rhythm instead of a flat wall."""
    db = 20 * np.log10(np.maximum(rms, 1e-9) / ref)
    return np.clip((db - floor_db) / -floor_db, 0, 1) ** curve


def pretty_name(spk, voice_id):
    """'daniel' -> 'Daniel'; ElevenLabs-style ids ('1kb4Md8n0k…') -> 'Voice A'."""
    if voice_id and re.fullmatch(r"[A-Za-z][a-z]{1,15}", voice_id):
        return voice_id.capitalize()
    return f"Voice {spk}"


PB_CANDIDATES = [pathlib.Path(__file__).resolve().parents[2] / "podcast-briefing/scripts/podcast.py",
                 pathlib.Path.home() / ".claude/skills/podcast-briefing/scripts/podcast.py"]


def make_stems(ep_dir):
    """Older episode folders have no per-voice stems: re-mix them with podcast-briefing (no TTS calls,
    same pack and settings from the manifest), which writes stems/ and updates manifest.json."""
    pb = next((p for p in PB_CANDIDATES if p.exists()), None)
    if not pb:
        raise SystemExit(f"{ep_dir} has no per-voice stems and podcast-briefing isn't installed to make them")
    print(f"no per-voice stems yet — re-mixing {ep_dir.name} with podcast-briefing (no TTS calls)…", flush=True)
    r = subprocess.run(["python3", str(pb), "remix", str(ep_dir)], capture_output=True, text=True)
    man = json.loads((ep_dir / "manifest.json").read_text())
    if r.returncode or not man.get("stems"):
        raise SystemExit(f"remix failed:\n{(r.stderr or r.stdout).strip()[-800:]}")
    return man


def load_source(src, names=None):
    """An episode folder from podcast-briefing (one track per voice) or any audio file (one track).

    Returns {"audio", "duration", "title", "tracks": [{"id", "name", "path"}], "manifest", "dir"}."""
    src = pathlib.Path(src).expanduser(); names = names or {}
    if not src.exists():
        raise SystemExit(f"not found: {src} — pass a podcast-briefing episode folder (with manifest.json) "
                         "or an audio file")
    if src.is_dir():
        man_p = src / "manifest.json"
        if not man_p.exists():
            raise SystemExit(f"{src} has no manifest.json — pass an episode folder or an audio file")
        man = json.loads(man_p.read_text())
        if not man.get("stems"):
            man = make_stems(src)
        voices = {}
        for s in man["segments"]:
            voices.setdefault(s["speaker"], s.get("voice"))
        tracks = [{"id": spk, "name": names.get(spk) or pretty_name(spk, voices.get(spk)),
                   "path": src / rel} for spk, rel in sorted(man["stems"].items()) if spk != "music"]
        title = ""
        sc = src / "script.md"
        if sc.exists():
            m = re.search(r"^title:\s*(.+)$", sc.read_text(), re.M)
            title = m.group(1).strip() if m else ""
        audio = src / "episode.mp3"
        return {"audio": audio, "duration": duration(audio), "title": title, "tracks": tracks,
                "manifest": man, "dir": src}
    return {"audio": src, "duration": duration(src), "title": src.stem.replace("_", " "),
            "tracks": [{"id": "voice", "name": names.get("voice", ""), "path": src}], "manifest": None, "dir": None}


def levels(tracks, hop):
    """Per-track bar levels (0..1) sharing one reference."""
    envs = [envelope(load_mono(t["path"]), SR, hop) for t in tracks]
    ref = reference(envs)
    return [to_level(e, ref) for e in envs]
