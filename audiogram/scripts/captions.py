"""Word-timed captions.

Two timing sources:
  script  – podcast-briefing episodes know every line's text and exactly when each clip plays;
            words are spread across the clip by length, with extra room after punctuation. Free, offline,
            spelling always right, usually within ~0.3 s.
  whisper – Groq Whisper word timestamps. For episodes the script words are *aligned* onto Whisper's timing
            (spelling from the script, timing from the audio); for plain audio files Whisper's words are used.
"""
import difflib, json, os, pathlib, re, subprocess

TAG_RX = re.compile(r"\[[^\]]*\]|<[^>]*>")
PAUSE_W = {",": 2.0, ";": 2.5, ":": 2.5, "—": 2.0, "–": 2.0, ".": 4.0, "!": 4.0, "?": 4.0, "…": 4.0}


def clean(text):
    return re.sub(r"\s+", " ", TAG_RX.sub(" ", text)).strip()


def distribute(text, start, end, speaker, kind="main"):
    """Spread the words of one clip over [start, end] by length; punctuation buys a pause after the word."""
    words = clean(text).split()
    if not words:
        return []
    core = [len(re.sub(r"\W", "", w)) + 1.5 for w in words]
    pause = [PAUSE_W.get(w[-1], 0.0) for w in words]
    pause[-1] = 0.0
    total = sum(core) + sum(pause)
    span, t, out = max(0.05, end - start), 0.0, []
    for w, c, p in zip(words, core, pause):
        s = start + t / total * span; t += c
        out.append({"text": w, "start": round(s, 3), "end": round(start + t / total * span, 3),
                    "speaker": speaker, "kind": kind})
        t += p
    return out


REACTION_RX = re.compile(r"^\d+r\d+_")


def words_from_manifest(man, ep_dir):
    """Every spoken clip in the timeline -> timed words (main lines and reactions)."""
    out = []
    for ev in man.get("timeline", []):
        if ev.get("track", "music") == "music" or "end" not in ev:
            continue
        txt = pathlib.Path(ep_dir) / "voice" / f"{ev['name']}.txt"
        if not txt.exists():
            continue
        if REACTION_RX.match(ev["name"]):            # a reaction shows as one phrase, not word by word
            if clean(txt.read_text()):
                out.append({"text": clean(txt.read_text()), "start": ev["start"], "end": ev["end"],
                            "speaker": ev["track"], "kind": "reaction"})
        else:
            out += distribute(txt.read_text(), ev["start"], ev["end"], ev["track"])
    return sorted(out, key=lambda w: w["start"])


# ---------- whisper ----------
def _secret(name):
    if os.environ.get(name):
        return os.environ[name]
    sops = pathlib.Path.home() / ".claude/skills/secrets.enc.yaml"
    if sops.exists():
        env = {k: os.environ[k] for k in ("PATH", "HOME", "SOPS_AGE_KEY_FILE", "GNUPGHOME") if k in os.environ}
        env.setdefault("SOPS_AGE_KEY_FILE", str(pathlib.Path.home() / ".config/sops/age/keys.txt"))
        r = subprocess.run(["sops", "-d", "--extract", f'["{name}"]', str(sops)], capture_output=True, text=True, env=env)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    raise SystemExit(f"{name} not found (env or SOPS) — needed for --timing whisper")


def whisper_words(audio, language=None, cache=None):
    """Groq Whisper word timestamps, cached as JSON next to the output."""
    if cache and pathlib.Path(cache).exists():
        return json.loads(pathlib.Path(cache).read_text())
    import requests
    data = {"model": "whisper-large-v3-turbo", "response_format": "verbose_json",
            "timestamp_granularities[]": "word"}
    if language:
        data["language"] = language
    with open(audio, "rb") as f:
        r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions",
                          headers={"Authorization": f"Bearer {_secret('GROQ_API_KEY')}"},
                          files={"file": (pathlib.Path(audio).name, f)}, data=data, timeout=300)
    r.raise_for_status()
    words = [{"text": w["word"].strip(), "start": w["start"], "end": w["end"]} for w in r.json().get("words", [])]
    if cache:
        pathlib.Path(cache).write_text(json.dumps(words, ensure_ascii=False))
    return words


def _norm(w):
    return re.sub(r"[^\w]", "", w.lower())


def align(script, asr):
    """Keep the script's words, take their times from the ASR words they match.
    Unmatched runs are spread evenly between the matched neighbours (or keep script timing at the edges)."""
    a, b = [_norm(w["text"]) for w in script], [_norm(w["text"]) for w in asr]
    times = [None] * len(script)
    for blk in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            times[blk.a + k] = (asr[blk.b + k]["start"], asr[blk.b + k]["end"])
    out, i = [dict(w) for w in script], 0
    while i < len(out):
        if times[i] is not None:
            out[i]["start"], out[i]["end"] = times[i]; i += 1; continue
        j = i
        while j < len(out) and times[j] is None:
            j += 1
        if 0 < i and j < len(out):                          # gap between two matched words
            lo, hi = times[i - 1][1], times[j][0]
            step = max(0.0, hi - lo) / (j - i)
            for k in range(i, j):
                out[k]["start"], out[k]["end"] = lo + (k - i) * step, lo + (k - i + 1) * step
        i = j
    return out


# ---------- pages ----------
def pages(words, max_words=6, max_chars=30, pause=0.6):
    """Group main words into short caption pages: break on speaker change, sentence end, a pause, or size."""
    out, cur = [], []
    for w in (w for w in words if w["kind"] == "main"):
        if cur and (w["speaker"] != cur[-1]["speaker"] or len(cur) >= max_words
                    or len(" ".join(x["text"] for x in cur + [w])) > max_chars
                    or w["start"] - cur[-1]["end"] > pause or re.search(r"[.!?…]$", cur[-1]["text"])):
            out.append(cur); cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return [{"speaker": p[0]["speaker"], "start": p[0]["start"], "end": p[-1]["end"], "words": p} for p in out]


def page_at(pgs, t, hold=0.5):
    """The page to show at time t: the most recently started one, held `hold` s after its last word."""
    cur = None
    for p in pgs:
        if p["start"] <= t <= p["end"] + hold:
            cur = p if cur is None or p["start"] > cur["start"] else cur
        elif p["start"] > t:
            break
    return cur


def reactions_at(words, t, hold=0.6):
    return [w for w in words if w["kind"] == "reaction" and w["start"] <= t <= w["end"] + hold]
