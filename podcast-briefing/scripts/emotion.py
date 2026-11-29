"""Emotion markup, tuned per TTS model.

Script authors write inline lowercase tags in square brackets:
    "[excited] Big news today."   "That's… [chuckle] not what I expected."
Two kinds:
  delivery  – how the following phrase is spoken (excited, calm, whisper…)
  nonverbal – a sound at that exact spot (laugh, chuckle, sigh, gasp)

Each provider "style" has its own allowed vocabulary and rules (GUIDES). When emotion is
enabled, the script is *written* with tags from the active style's guide
(`podcast.py emotion-guide` prints it), lint checks tags against it, and render()
translates neutral names into the provider's native syntax. Emotion off => tags stripped.
"""
import re

CORE_DELIVERY = {"excited", "cheerful", "warm", "calm", "serious", "curious", "confident",
                 "surprised", "thoughtful", "playful", "whisper"}
CORE_NONVERBAL = {"laugh", "chuckle", "sigh", "gasp"}

GUIDES = {
    "elevenlabs": {
        "label": "ElevenLabs v3 / v4 audio tags",
        "delivery": sorted(CORE_DELIVERY | {"sarcastic", "mischievously", "deadpan", "impressed",
                                            "reassuring", "hesitant", "dramatic", "sad", "urgent"}),
        "nonverbal": sorted(CORE_NONVERBAL | {"laughs harder", "clears throat", "exhales"}),
        "rules": [
            "Tags are free-form; the listed ones are tested-safe. One emotion per phrase.",
            "Put a delivery tag at the START of a sentence; v4 carries the tone across the line.",
            "Nonverbal tags go exactly where the sound happens: 'Honestly? [laugh] No.'",
            "Ellipses (…) and em dashes add hesitation and pauses; SSML <break> is not supported.",
            "Only eleven_v3 / eleven_v4 / eleven_v4_turbo honour tags; other models will read them aloud.",
        ],
        "native": {"whisper": "[whispers]", "laugh": "[laughs]", "chuckle": "[chuckles]",
                   "sigh": "[sighs]", "gasp": "[gasps]"},
        "freeform": True,
    },
    "orpheus-directions": {
        "label": "Orpheus v1 on Groq — vocal directions",
        "delivery": sorted(CORE_DELIVERY | {"friendly", "casual", "professionally", "authoritatively",
                                            "formally", "dramatic", "deadpan", "sarcastic", "breathy"}),
        "nonverbal": sorted(CORE_NONVERBAL),
        "rules": [
            "Directions are 1–2 word adjectives/adverbs in brackets, placed before the phrase.",
            "More directions = more acted; none = natural conversational cadence. Use sparingly.",
            "Each request is ≤200 characters, so the text is chunked by sentence: put a direction "
            "at the start of every sentence that should carry it.",
            "English only. Nonverbal sounds are mapped to directions ([laughing]…) — verify by ear.",
        ],
        "native": {"laugh": "[laughing]", "chuckle": "[chuckling]", "sigh": "[sighing]", "gasp": "[gasping]"},
        "freeform": True,
    },
    "orpheus-tokens": {
        "label": "Open-source Orpheus 0.1 (local server) — sound tokens",
        "delivery": [],
        "nonverbal": sorted(CORE_NONVERBAL | {"cough", "sniffle", "groan", "yawn"}),
        "rules": [
            "Only nonverbal sound tokens exist; delivery/emotion words are NOT supported and are dropped.",
            "Convey mood through wording and punctuation instead (short sentences, '!', '…').",
            "Place tokens exactly where the sound happens; at most one per sentence.",
        ],
        "native": {t: f"<{t}>" for t in CORE_NONVERBAL | {"cough", "sniffle", "groan", "yawn"}},
        "freeform": False,
    },
}

TAG_RE = re.compile(r"\[([a-z][a-z \-]{1,30})\]")


def tags(text):
    return [m.group(1) for m in TAG_RE.finditer(text)]


def allowed(style):
    g = GUIDES[style]
    return set(g["delivery"]) | set(g["nonverbal"])


def unsupported(text, style):
    """Tags the style can't voice (dropped for token styles, untested for free-form)."""
    return sorted({t for t in tags(text) if t not in allowed(style)})


def strip(text):
    return re.sub(r"\s{2,}", " ", TAG_RE.sub("", text)).strip()


def render(text, style, enabled):
    if not enabled or style is None:
        return strip(text)
    g = GUIDES[style]

    def sub(m):
        t = m.group(1)
        if t in g["native"]:
            return g["native"][t]
        if g["freeform"]:
            return f"[{t}]"
        return ""

    return re.sub(r"\s{2,}", " ", TAG_RE.sub(sub, text)).strip()


def guide_text(style):
    g = GUIDES[style]
    lines = [f"# Emotion markup for: {g['label']}  (style: {style})", "",
             "Write tags as lowercase words in square brackets; they are converted to native syntax at build time.", ""]
    lines.append("Delivery tags (start of phrase): " + (", ".join(f"[{t}]" for t in g["delivery"]) or "— none supported —"))
    lines.append("Nonverbal tags (at the sound):   " + ", ".join(f"[{t}]" for t in g["nonverbal"]))
    lines += ["", "Rules:"] + [f"- {r}" for r in g["rules"]]
    lines += ["", "House rules for briefings: news stays mostly untagged; tag reactions, jokes, transitions.",
              "Dialogue/banter can carry one tag every 1–2 sentences. Never tag two adjacent words."]
    return "\n".join(lines)
