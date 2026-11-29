"""FFmpeg assembly: level voices, place ident / stings / outro from a sound pack,
lay out turns (segmented: stings between turns; live: short gaps, overlaps, reactions),
two-pass loudnorm to -16 LUFS / -1.5 dBTP (stays under -1 dBTP after MP3 encode)."""
import json, pathlib, subprocess

VOICE_LUFS, MUSIC_LUFS = -18.0, -21.0   # music sits ~3 LU under speech
INTRO_OVERLAP = 0.8                    # first voice enters this long before the ident ends
STING_GAP = 0.12                       # breath after a segment before the sting
STING_TAIL_OVERLAP = 0.2               # next voice enters over the sting's last 0.2 s
OUTRO_GAP = 0.25
TRIM = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,"
        "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.12,areverse")


def ff(*a):
    return subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-y", *map(str, a)],
                          capture_output=True, text=True, check=True)


def dur(p):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                          "-of", "csv=p=0", str(p)]))


def _loudnorm_json(p, af="loudnorm=print_format=json"):
    err = ff("-i", p, "-af", af, "-f", "null", "-").stderr
    return json.loads(err[err.rindex("{"):err.rindex("}") + 1])


def measure(p):
    m = _loudnorm_json(p)
    return {"lufs": float(m["input_i"]), "true_peak": float(m["input_tp"])}


def level(src, dst, target, pre_af=""):
    tmp = dst.with_name("_" + dst.name)
    ff("-i", src, *(["-af", pre_af] if pre_af else []), "-ar", "44100", "-ac", "2", tmp)
    ff("-i", tmp, "-af", f"volume={target - measure(tmp)['lufs']:.2f}dB", "-c:a", "pcm_s16le", dst)
    tmp.unlink()
    return dst


LIVE_GAP = 0.25          # default breath between turns in live mode
MIN_TURN_LEAD = 0.6      # an overlapping turn never starts earlier than this after the previous one
REACTION_DB = -4.0       # reactions sit a little under the main voice, like an off-mic "mm-hm"
REACTION_LAG = 0.12      # reactions land just after the word they follow
DUCK_LEVEL, DUCK_RAMP = 0.55, 0.15   # the interrupted voice dips ~5 dB over 150 ms


def natural_gap(prev, nxt):
    """Gap in seconds between two turns when the script gives no +/- modifier (live mode).

    prev / nxt are turn dicts: {"speaker", "text", "dur", ...}; prev["text"] is what was just said.
    Return a small positive number for a pause, or a negative one for an automatic overlap.
    """
    # TODO(you): shape the default rhythm of a live conversation here (see notes in the PR/chat).
    return LIVE_GAP


def _as_turns(items):
    """Accept plain voice paths (old callers) or turn dicts from build/remix."""
    return [it if isinstance(it, dict) else {"file": it} for it in items]


def plan_timeline(turns, cue_durs, mode="segmented"):
    """Pure timing: where every clip starts. turns carry measured "dur" (and reactions theirs).
    Returns events [(kind, key, start, extra)] — kept separate from ffmpeg so it is testable."""
    events = [("cue", "ident", 0.0, {})]
    t = cue_durs["ident"] - INTRO_OVERLAP
    prev, prev_ev, n_sting = None, None, 0
    for i, tr in enumerate(turns):
        if prev is not None:
            sting = tr.get("sting")
            if sting is None:
                sting = mode == "segmented" and tr.get("gap") is None
            prev_end = prev["_start"] + prev["dur"]
            if sting:
                name = f"sting{n_sting % 3 + 1}"; n_sting += 1      # rotate the three stings
                s = prev_end + STING_GAP; events.append(("cue", name, s, {}))
                t = s + cue_durs[name] - STING_TAIL_OVERLAP
            else:
                gap = tr["gap"] if tr.get("gap") is not None else natural_gap(prev, tr)
                t = max(prev_end + gap, prev["_start"] + MIN_TURN_LEAD)
                if t < prev_end:                                    # interruption: dip the tail
                    prev_ev[3]["duck_from"] = round(t - prev["_start"], 3)
        tr["_start"] = t
        ev = ("voice", i, t, {}); events.append(ev)
        for j, r in enumerate(tr.get("overlays", [])):
            at = t + r["at"] * tr["dur"] + REACTION_LAG
            at = min(max(at, t + 0.3), t + tr["dur"] - 0.1)
            events.append(("reaction", (i, j), at, {}))
        prev, prev_ev = tr, ev
    speech_end = max(s + (turns[k[0]]["overlays"][k[1]]["dur"] if kind == "reaction" else turns[k]["dur"])
                     for kind, k, s, _ in events if kind != "cue")
    events.append(("cue", "outro", speech_end + OUTRO_GAP, {}))
    return events


def _speaker_of(stem):
    """'03_A' / '04r1_B' -> 'A' / 'B' (file naming used by build)."""
    return stem.rsplit("_", 1)[-1] if "_" in stem else "voice"


def _render(clips, dst, codec_args):
    """clips: [(path, pre_filter, delay_ms, group)] -> one mixed file."""
    ins, filt = [], []
    for k, (path, pre_f, ms, _) in enumerate(clips):
        ins += ["-i", path]; filt.append(f"[{k}:a]{pre_f}adelay={ms}|{ms}[e{k}]")
    filt.append("".join(f"[e{k}]" for k in range(len(clips))) +
                f"amix=inputs={len(clips)}:normalize=0:dropout_transition=0[mix]")
    ff(*ins, "-filter_complex", ";".join(filt), "-map", "[mix]", *codec_args, dst)


def mix(voice_files, pack_dir, out_mp3, work, mode="segmented", stems_dir=None):
    work = pathlib.Path(work); work.mkdir(parents=True, exist_ok=True)
    cue = {n: level(pack_dir / f"{n}.mp3", work / f"{n}.wav", MUSIC_LUFS)
           for n in ("ident", "sting1", "sting2", "sting3", "outro")}
    turns = _as_turns(voice_files)
    for i, tr in enumerate(turns):
        tr["_wav"] = level(tr["file"], work / f"v{i:02d}.wav", VOICE_LUFS, TRIM); tr["dur"] = dur(tr["_wav"])
        for j, r in enumerate(tr.get("overlays", [])):
            r["_wav"] = level(r["file"], work / f"v{i:02d}r{j}.wav", VOICE_LUFS + REACTION_DB, TRIM)
            r["dur"] = dur(r["_wav"])
    events = plan_timeline(turns, {n: dur(p) for n, p in cue.items()}, mode)

    clips, timeline = [], []
    for kind, key, start, extra in events:
        if kind == "cue":
            path, name, group = cue[key], key, "music"
        elif kind == "voice":
            tr = turns[key]; path, name = tr["_wav"], pathlib.Path(tr["file"]).stem
            group = tr.get("speaker") or _speaker_of(name)
        else:
            r = turns[key[0]]["overlays"][key[1]]; path, name = r["_wav"], pathlib.Path(r["file"]).stem
            group = r.get("speaker") or _speaker_of(name)
        pre_f = ""
        if "duck_from" in extra:
            d0 = extra["duck_from"]
            pre_f = (f"volume='if(lt(t,{d0}),1,max({DUCK_LEVEL},1-(t-{d0})/{DUCK_RAMP}*{1 - DUCK_LEVEL}))'"
                     ":eval=frame,")
        clips.append((path, pre_f, int(round(start * 1000)), group))
        timeline.append({"name": name, "start": round(start, 2), "end": round(start + dur(path), 2),
                         "track": group, **extra})
    pre = work / "premaster.wav"
    # float premaster: two voices overlapping can sum past 0 dBFS — loudnorm below brings it back
    _render(clips, pre, ["-c:a", "pcm_f32le"])
    if stems_dir:                      # one track per voice (+ music), same timing as the mix
        stems_dir = pathlib.Path(stems_dir); stems_dir.mkdir(parents=True, exist_ok=True)
        for g in sorted({c[3] for c in clips}):
            _render([c for c in clips if c[3] == g], stems_dir / f"{g}.wav",
                    ["-ac", "1", "-ar", "22050", "-c:a", "pcm_s16le"])

    m = _loudnorm_json(pre, "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json")
    ln = (f"loudnorm=I=-16:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
          f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    ff("-i", pre, "-af", f"{ln},aresample=44100", "-b:a", "192k", out_mp3)
    return timeline


# ---------- pack creation (auto-cut from one generated theme) ----------
def rms_curve(p, win=0.1):
    err = ff("-i", p, "-af", f"aresample=44100,asetnsamples={int(44100 * win)},astats=metadata=1:reset=1,"
             "ametadata=print:key=lavfi.astats.Overall.RMS_level", "-f", "null", "-").stderr
    return [float(l.split("=")[1]) for l in err.splitlines() if "RMS_level=" in l]


def cut_pack(theme, out_dir, bpm=140, win=0.1):
    """onset / end of loud body / end of tail -> ident, 3 beat-aligned 0.8 s stings, outro."""
    r = rms_curve(theme, win); mx = max(r); beat = 60 / bpm
    onset = next(i for i, v in enumerate(r) if v > mx - 20) * win
    body_end = (max(i for i, v in enumerate(r) if v > mx - 8) + 1) * win
    tail_end = (max(i for i, v in enumerate(r) if v > mx - 45) + 1) * win
    o_start = max(onset + 3.6, body_end - 2.0)
    o_len = min(4.5, max(3.0, tail_end - o_start))
    lo, hi = onset + 2 * beat, min(body_end - 1.2, o_start - 0.8)
    grid = [onset + k * 2 * beat for k in range(200) if lo <= onset + k * 2 * beat <= hi] or [lo]
    picks = [grid[round(j * (len(grid) - 1) / 2)] for j in range(3)]
    cues = {"ident": (onset, 3.6, 0.005, 0.8), "outro": (o_start, o_len, 0.1, 0.5)}
    cues.update({f"sting{j}": (st, 0.8, 0.01, 0.3) for j, st in enumerate(picks, 1)})
    out_dir = pathlib.Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    for n, (ss, ln, fi, fo) in cues.items():
        ff("-i", theme, "-af", f"atrim={ss}:{ss + ln},asetpts=PTS-STARTPTS,afade=t=in:d={fi},"
           f"afade=t=out:st={ln - fo}:d={fo}", "-b:a", "192k", out_dir / f"{n}.mp3")
    return {n: {"start": round(c[0], 2), "len": round(c[1], 2)} for n, c in cues.items()}
