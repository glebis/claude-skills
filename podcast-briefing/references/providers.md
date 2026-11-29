# Providers — details and gotchas

## ElevenLabs
- Model `eleven_v4` (default; 90+ languages, audio tags). `eleven_v3` also takes tags; `eleven_multilingual_v2` does not —
  with it, emotion tags are stripped (tag style `none`).
- `language_code` is sent explicitly from the script's `language`.
- Voice settings live in `providers.elevenlabs` (speed ~1.1 reads like a brisk bulletin; >1.15 starts to sound rushed).
  When emotion is on, `emotion_overrides` lowers stability / raises style so tags have room.
- Plan limits seen on Starter: `mp3_44100_192` is Creator+ (default is `mp3_44100_128`); 2–3 concurrent requests.
- Voices from the public library must be added to the account first (`setup --add-library-voice`), which takes a slot.
- Voices are trained per language: a Russian-native voice reads English with an accent. `setup --check` lists
  verified languages.
- Music (`pack-new`): `/v1/music`, `force_instrumental`. Generate ~10 s with "immediate start … decisive ending";
  the cutter finds onset / loud body / tail by RMS and cuts on a 140 BPM grid (`--bpm` if different).

## Orpheus (Canopy Labs)
- `groq` backend: `canopylabs/orpheus-v1-english` at `https://api.groq.com/openai/v1/audio/speech`, key `GROQ_API_KEY`.
  English only, **200 characters per request** (we chunk by sentence and join with 90 ms gaps), WAV only.
  Voices: autumn, diana, hannah (f) · austin, daniel, troy (m). Directions are free-form 1–2 words, e.g.
  `[cheerful]`, `[professionally]`, `[whisper]`, `[deadpan]`. Nonverbal sounds are mapped to directions
  (`[laughing]`…) — not documented by Groq, check by ear.
- `local` backend: any OpenAI-compatible server running open-source Orpheus 0.1 (e.g. Orpheus-FastAPI / LM Studio bridge).
  Set `providers.orpheus.backends.local.base_url` / `model`. Voices tara, leah, jess, leo, dan, mia, zac, zoe.
  Only sound tokens `<laugh> <chuckle> <sigh> <cough> <sniffle> <groan> <yawn> <gasp>`; delivery words are unsupported.

## Adding a provider
Create `scripts/providers/<name>.py` with a `Provider` class (`tag_style`, `languages`, `synth`, `list_voices`,
`check_voice`), register it in `providers/__init__.py`, add defaults in `config.DEFAULTS["providers"]`, and — if it
has its own tag syntax — a `GUIDES` entry in `emotion.py`.
