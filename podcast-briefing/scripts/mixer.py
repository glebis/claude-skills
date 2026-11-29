"""FFmpeg assembly: level voices, place ident / stings / outro from a sound pack,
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


def mix(voice_files, pack_dir, out_mp3, work):
    work = pathlib.Path(work); work.mkdir(parents=True, exist_ok=True)
    cue = {n: level(pack_dir / f"{n}.mp3", work / f"{n}.wav", MUSIC_LUFS)
           for n in ("ident", "sting1", "sting2", "sting3", "outro")}
    vox = [level(v, work / f"v{i:02d}.wav", VOICE_LUFS, TRIM) for i, v in enumerate(voice_files)]

    events, t = [("ident", cue["ident"], 0.0)], dur(cue["ident"]) - INTRO_OVERLAP
    for i, v in enumerate(vox):
        events.append((pathlib.Path(voice_files[i]).stem, v, t)); t += dur(v)
        if i < len(vox) - 1:
            name = f"sting{i % 3 + 1}"                    # rotate the three stings
            s = t + STING_GAP; events.append((name, cue[name], s))
            t = s + dur(cue[name]) - STING_TAIL_OVERLAP
    events.append(("outro", cue["outro"], t + OUTRO_GAP))

    ins, filt = [], []
    for k, (_, path, start) in enumerate(events):
        ins += ["-i", path]; ms = int(round(start * 1000))
        filt.append(f"[{k}:a]adelay={ms}|{ms}[e{k}]")
    filt.append("".join(f"[e{k}]" for k in range(len(events))) +
                f"amix=inputs={len(events)}:normalize=0:dropout_transition=0[mix]")
    pre = work / "premaster.wav"
    ff(*ins, "-filter_complex", ";".join(filt), "-map", "[mix]", "-c:a", "pcm_s16le", pre)

    m = _loudnorm_json(pre, "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json")
    ln = (f"loudnorm=I=-16:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
          f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    ff("-i", pre, "-af", f"{ln},aresample=44100", "-b:a", "192k", out_mp3)
    return [{"name": n, "start": round(s, 2)} for n, _, s in events]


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
