"""TTS providers. Each exposes:
    tag_style            -> emotion.GUIDES key (or None)
    languages            -> list of ISO codes, or None for "any"
    synth(text, voice, out_stem, language, emotion_on) -> written file path (mp3/wav)
    list_voices()        -> [(id, name, note)]
    check_voice(voice)   -> (ok: bool, message: str)
"""
from . import elevenlabs, orpheus

REGISTRY = {"elevenlabs": elevenlabs.Provider, "orpheus": orpheus.Provider}


def get(name, cfg):
    if name not in REGISTRY:
        raise SystemExit(f"unknown provider '{name}' (have: {', '.join(REGISTRY)})")
    return REGISTRY[name](cfg["providers"][name])
