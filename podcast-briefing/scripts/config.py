"""Config + secrets for podcast-briefing.

Config lives outside the repo: ~/.config/podcast-briefing/config.json
(override with PODCAST_BRIEFING_CONFIG). `podcast.py setup` writes it.
"""
import copy, json, os, pathlib, subprocess

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
CONFIG_PATH = pathlib.Path(os.environ.get("PODCAST_BRIEFING_CONFIG",
                                          pathlib.Path.home() / ".config/podcast-briefing/config.json"))
USER_PACKS = CONFIG_PATH.parent / "packs"
BUILTIN_PACKS = SKILL_DIR / "assets/packs"

DEFAULTS = {
    "provider": "elevenlabs",
    "language": "en",
    "pack": "warm",
    "emotion": False,
    "target_seconds": [60, 90],
    "providers": {
        "elevenlabs": {
            "model": "eleven_v4",
            "output_format": "mp3_44100_128",
            "speed": 1.1,
            "stability": 0.5,
            "similarity_boost": 0.75,
            "style": 0.2,
            # applied on top when emotion markup is enabled (tags need room to act)
            "emotion_overrides": {"stability": 0.35, "style": 0.45},
            # ElevenLabs premade voices as neutral defaults; `setup` replaces them
            "voices": {"A": "pNInz6obpgDQGcFmaJgB", "B": "21m00Tcm4TlvDq8ikWAM"},
        },
        "orpheus": {
            "backend": "groq",  # groq | local
            "backends": {
                "groq": {
                    "base_url": "https://api.groq.com/openai/v1",
                    "model": "canopylabs/orpheus-v1-english",
                    "key_name": "GROQ_API_KEY",
                    "max_chars": 200,
                    "tag_style": "orpheus-directions",
                    "languages": ["en"],
                },
                "local": {  # any OpenAI-compatible Orpheus server (Orpheus-FastAPI, LM Studio bridge…)
                    "base_url": "http://localhost:5005/v1",
                    "model": "orpheus",
                    "key_name": None,
                    "max_chars": 600,
                    "tag_style": "orpheus-tokens",
                    "languages": ["en"],
                },
            },
            "voices": {"A": "troy", "B": "hannah"},
        },
    },
}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load():
    user = json.loads(CONFIG_PATH.read_text()) if CONFIG_PATH.exists() else {}
    return _merge(DEFAULTS, user)


def save_user(updates):
    """Merge `updates` into the user config file (only user-set values are stored)."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    user = json.loads(CONFIG_PATH.read_text()) if CONFIG_PATH.exists() else {}
    user = _merge(user, updates)
    CONFIG_PATH.write_text(json.dumps(user, indent=2, ensure_ascii=False) + "\n")
    return CONFIG_PATH


def get_secret(name):
    """env var -> SOPS file -> elevenlabs-tts/.env. Never prints the value."""
    if not name:
        return None
    if os.environ.get(name):
        return os.environ[name]
    sops_file = pathlib.Path(os.environ.get("PODCAST_SOPS_FILE", pathlib.Path.home() / ".claude/skills/secrets.enc.yaml"))
    if sops_file.exists():
        env = dict(os.environ)
        env.setdefault("SOPS_AGE_KEY_FILE", str(pathlib.Path.home() / ".config/sops/age/keys.txt"))
        try:
            val = subprocess.run(["sops", "-d", "--extract", f'["{name}"]', str(sops_file)],
                                 capture_output=True, text=True, env=env, timeout=20).stdout.strip()
            if val:
                return val
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass
    dotenv = pathlib.Path.home() / ".claude/skills/elevenlabs-tts/.env"
    if dotenv.exists():
        for line in dotenv.read_text().splitlines():
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def pack_dir(name):
    for root in (USER_PACKS, BUILTIN_PACKS):
        d = root / name
        if (d / "ident.mp3").exists():
            return d
    raise SystemExit(f"sound pack '{name}' not found (have: {', '.join(list_packs())})")


def list_packs():
    seen = []
    for root in (USER_PACKS, BUILTIN_PACKS):
        if root.exists():
            seen += [d.name for d in sorted(root.iterdir()) if (d / "ident.mp3").exists() and d.name not in seen]
    return seen
