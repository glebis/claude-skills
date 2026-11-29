"""Turn raw text into a podcast script and lint it for read-aloud problems.

Script format (script.md):

    ---
    title: AI Briefing
    language: en
    ---

    ## A
    First segment, voice A. Inline emotion tags allowed: [excited] …

    ## B
    Second segment, voice B.

Live mixing (front matter `mix: live`, config "mix", or `build --mix live`):

    ## B -0.4         B cuts in 0.4 s before A finishes (A's tail dips under B)
    ## A +0.8         a deliberate pause before A
    ## A sting        play a sting before this turn (live mode has none by default)
    ## B nosting      no sting here (segmented mode)
    That's the plan {A: mm-hm} for next quarter.
                      a short reaction by A, laid over B at that point of the line

Header modifiers work in both modes; an explicit +/- gap also drops the sting there.

`prep`  = safe mechanical cleanup (markdown, links, whitespace) + segmenting.
`lint`  = report what a TTS would read badly (URLs, long numbers, tables, code…).
Rewriting flagged items is a judgement call left to the agent (see SKILL.md).
"""
import re
import emotion

WPM = {"en": 165, "ru": 140}          # measured at speed ~1.1 on eleven_v4
MUSIC_OVERHEAD_S = {"base": 3.6 - 0.8 + 3.3, "per_gap": 0.6}  # ident-overlap + outro, per sting


# ---------- script I/O ----------
def parse_script(text):
    meta, body = {}, text
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if m:
        body = text[m.end():]
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
    segs = []
    for m in re.finditer(r"^## +([A-Za-z0-9_-]+)([^\n]*)\n(.*?)(?=^## |\Z)", body, re.S | re.M):
        txt = re.sub(r"\s+", " ", m.group(3)).strip()
        if txt:
            host, overlays = split_overlays(txt)
            segs.append({"speaker": m.group(1).upper(), "text": host, "overlays": overlays,
                         **header_mods(m.group(2))})
    return meta, segs


OVERLAY_RX = re.compile(r"\{([A-Za-z0-9_-]+):\s*([^{}]+?)\s*\}")


def header_mods(rest):
    """'-0.4' / '+0.8' -> gap seconds (negative = overlap); 'sting' / 'nosting' -> sting flag.
    Anything else on the header line (a label like '— intro') is ignored."""
    gap, sting = None, None
    for tok in rest.split():
        if re.fullmatch(r"[+-]\d*\.?\d+", tok):
            gap = float(tok)
        elif tok.lower() in ("sting", "nosting"):
            sting = tok.lower() == "sting"
    return {"gap": gap, "sting": sting}


def split_overlays(text):
    """Pull '{B: mm-hm}' reactions out of a turn. Each keeps `at`: its position as a fraction
    of the spoken (tag-stripped) host text — the mixer turns that into seconds."""
    host, overlays, pos = "", [], 0
    for m in OVERLAY_RX.finditer(text):
        host += text[pos:m.start()]; pos = m.end()
        overlays.append({"speaker": m.group(1).upper(), "text": m.group(2), "_before": host})
    host = re.sub(r"\s+([,.!?;:…])", r"\1", re.sub(r"\s{2,}", " ", host + text[pos:])).strip()
    total = max(1, len(emotion.strip(host)))
    for o in overlays:
        o["at"] = round(min(1.0, len(emotion.strip(o.pop("_before"))) / total), 3)
    return host, overlays


def dump_script(meta, segs):
    head = "---\n" + "".join(f"{k}: {v}\n" for k, v in meta.items()) + "---\n"
    def hdr(s):
        mods = ([f"{s['gap']:+g}"] if s.get("gap") is not None else []) + \
               ({True: ["sting"], False: ["nosting"]}.get(s.get("sting"), []))
        return " ".join([f"## {s['speaker']}", *mods])
    return head + "".join(f"\n{hdr(s)}\n{s['text']}\n" for s in segs)


# ---------- prep ----------
def clean_markdown(text):
    t = text.replace("\r\n", "\n")
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)                   # images
    t = re.sub(r"\[([^\]]+)\]\((?:[^)(]|\([^)]*\))*\)", r"\1", t)  # [text](url) -> text
    t = re.sub(r"<(https?://[^>]+)>", r"\1", t)                  # <url> -> url (lint flags it)
    t = re.sub(r"</?(?:b|i|em|strong|span|p|br|div)[^>]*>", "", t)
    t = re.sub(r"(\*\*|__)(.+?)\1", r"\2", t)                    # bold
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", t)  # italics
    t = re.sub(r"^>\s?", "", t, flags=re.M)                      # quotes
    t = re.sub(r"^\s*[-*•]\s+", "", t, flags=re.M)               # bullets -> lines
    t = re.sub(r"^\s*\d+[.)]\s+", "", t, flags=re.M)             # numbered list markers
    t = re.sub(r"[ \t]+", " ", t)
    return t.strip()


def prep(raw, language="en", speakers=("A", "B"), title="Briefing"):
    """Headings and blank lines start new segments; segments alternate speakers."""
    raw = raw.replace("\r\n", "\n")
    blocks, cur = [], []
    for line in raw.split("\n"):
        if re.match(r"^#{1,6}\s", line) or not line.strip():
            if cur:
                blocks.append("\n".join(cur)); cur = []
            continue  # headings are dropped (they're structure, not speech)
        cur.append(line)
    if cur:
        blocks.append("\n".join(cur))
    segs = []
    for i, b in enumerate(blocks):
        txt = re.sub(r"\s+", " ", clean_markdown(b)).strip()
        if txt:
            segs.append({"speaker": speakers[len(segs) % len(speakers)], "text": txt})
    return dump_script({"title": title, "language": language}, segs)


# ---------- lint ----------
RULES = [
    # code, severity, regex, message  (order matters: earlier spans win)
    ("email", "error", r"\b[\w.+-]+@[\w-]+\.[\w.]+\b", "e-mail address — not speakable, drop or describe"),
    ("url", "error", r"\bhttps?://\S+|\bwww\.\S+|\b[\w-]+\.(?:com|org|net|io|ai|dev|ru|de|co|gov|edu)(?:/\S*)?\b",
     "URL/domain — say the site name in words or drop it"),
    ("code", "error", r"```|`[^`]+`", "code/inline code — describe in words"),
    ("table", "error", r"^\s*\|.*\|\s*$|^\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+$", "table row — summarise the point instead"),
    ("long-number", "error", r"(?<![\w.,])\d{5,}(?![\w])", "long digit run — round it or say it in words"),
    ("number-group", "warning", r"\b\d{1,3}(?:[,\s]\d{3}){2,}(?:\.\d+)?\b", "big grouped number — round ('about 1.2 million')"),
    ("decimal", "warning", r"\b\d+\.\d{3,}\b", "too many decimals — round"),
    ("id-hash", "error", r"\b(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{12,}\b",
     "looks like an ID/hash — drop it"),
    ("model-name", "warning", r"\b(?=[\w.-]{12,})(?=[\w.-]*\d)(?=[\w.-]*[A-Za-z])[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+){2,}\b",
     "model/version name — write it the way it's said ('Llama 3.1, 405 billion')"),
    ("phone", "error", r"\+?\d[\d ()-]{8,}\d", "phone-like digit sequence — drop it"),
    ("ref", "warning", r"\[\d+(?:[,–-]\d+)*\]|\(\s*[A-Z][a-z]+ et al\.?,? \d{4}\s*\)|\^\d+", "citation marker — drop it"),
    ("markdown", "warning", r"^#{1,6}\s|^\s*[-*•]\s|\*\*|__|^>\s", "leftover markdown — run prep or rewrite"),
    ("symbol", "warning", r"[→←↑↓⇒•§©®™±≈≠≤≥∞✓✔✗❌✅]|[\U0001F300-\U0001FAFF☀-➿]",
     "symbol/emoji the voice will misread or skip"),
    ("slash", "info", r"\b\w+/\w+\b", "slash pair ('and/or', 'Q3/Q4') — say it out"),
    ("ampersand", "info", r"\s&\s", "'&' — write 'and'"),
]


LIVE_GAP_ESTIMATE = 0.25


def transition_estimate(seg, mode):
    """Seconds added (or removed, when negative) between the previous turn and this one."""
    sting = seg.get("sting")
    if sting is None:
        sting = mode == "segmented" and seg.get("gap") is None
    if sting:
        return MUSIC_OVERHEAD_S["per_gap"]
    return seg["gap"] if seg.get("gap") is not None else LIVE_GAP_ESTIMATE


def _sentences(text):
    return [s for s in re.split(r"(?<=[.!?…])\s+", emotion.strip(text)) if s]


def lint(script_text, cfg=None, tag_style=None, emotion_on=False):
    meta, segs = parse_script(script_text)
    issues = []
    if not segs:
        issues.append({"seg": None, "code": "no-segments", "severity": "error",
                       "msg": "no '## A' / '## B' segments found", "match": ""})
    for i, s in enumerate(segs, 1):
        body = s["text"]
        taken = []  # spans already reported — a domain inside a URL is one issue, not three
        for code, sev, rx, msg in RULES:
            for m in re.finditer(rx, body, re.M):
                if any(m.start() < e and m.end() > b for b, e in taken):
                    continue
                taken.append(m.span())
                issues.append({"seg": i, "code": code, "severity": sev, "msg": msg, "match": m.group(0)[:60]})
        for sent in _sentences(body):
            n = len(sent.split())
            if n > 35:
                issues.append({"seg": i, "code": "long-sentence", "severity": "warning",
                               "msg": f"{n}-word sentence — split it for breath", "match": sent[:60] + "…"})
        if len(body.split()) > 130:
            issues.append({"seg": i, "code": "long-segment", "severity": "warning",
                           "msg": f"{len(body.split())} words — over ~50 s for one voice", "match": ""})
        for o in s.get("overlays", []):
            n = len(emotion.strip(o["text"]).split())
            if o["speaker"] == s["speaker"]:
                issues.append({"seg": i, "code": "self-reaction", "severity": "error",
                               "msg": "a reaction must come from the other voice", "match": o["text"]})
            elif n > 6:
                issues.append({"seg": i, "code": "long-reaction", "severity": "warning",
                               "msg": f"{n}-word reaction — make it its own turn with a negative gap", "match": o["text"]})
            if o["at"] < 0.15:
                issues.append({"seg": i, "code": "early-reaction", "severity": "warning",
                               "msg": "reaction right at the start of a turn — move it after the first phrase",
                               "match": o["text"]})
        if s.get("gap") is not None and i == 1:
            issues.append({"seg": i, "code": "gap-first", "severity": "info",
                           "msg": "gap on the first turn is ignored (it enters over the ident)", "match": ""})
        elif s.get("gap") is not None and s["gap"] < -1.5:
            issues.append({"seg": i, "code": "deep-overlap", "severity": "warning",
                           "msg": f"{-s['gap']:g} s of crosstalk — both lines get hard to follow past ~1 s",
                           "match": ""})
        if tag_style:
            tg = emotion.tags(body)
            if tg and not emotion_on:
                issues.append({"seg": i, "code": "tags-off", "severity": "info",
                               "msg": "emotion tags present but emotion is off — they will be stripped",
                               "match": ", ".join(sorted(set(tg)))})
            bad = emotion.unsupported(body, tag_style) if emotion_on else []
            if bad:
                sev = "warning" if emotion.GUIDES[tag_style]["freeform"] else "error"
                issues.append({"seg": i, "code": "tag-unsupported", "severity": sev,
                               "msg": f"not in the {tag_style} tag list" + ("" if sev == "warning" else " — will be dropped"),
                               "match": ", ".join(bad)})
    lang = meta.get("language", (cfg or {}).get("language", "en"))
    words = sum(len(emotion.strip(s["text"]).split()) for s in segs)
    mode = meta.get("mix", (cfg or {}).get("mix", "segmented"))
    est = words / WPM.get(lang, 150) * 60 + MUSIC_OVERHEAD_S["base"] + \
        sum(transition_estimate(s, mode) for s in segs[1:])
    lo, hi = (cfg or {}).get("target_seconds", [60, 90])
    stats = {"segments": len(segs), "words": words, "chars": sum(len(s["text"]) for s in segs),
             "reactions": sum(len(s.get("overlays", [])) for s in segs), "mix": mode,
             "estimated_seconds": round(est, 1), "target": [lo, hi], "language": lang}
    if est > hi:
        issues.append({"seg": None, "code": "too-long", "severity": "warning",
                       "msg": f"estimated {est:.0f}s > {hi}s target — cut ~{int((est - hi) / 60 * WPM.get(lang, 150))} words",
                       "match": ""})
    elif est < lo:
        issues.append({"seg": None, "code": "too-short", "severity": "info",
                       "msg": f"estimated {est:.0f}s < {lo}s target", "match": ""})
    return issues, stats
