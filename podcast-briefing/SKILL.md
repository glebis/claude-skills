---
name: podcast-briefing
description: This skill should be used to turn any text (news digest, notes, article, brief) into a short multi-voice podcast MP3 with intro, stings and outro. Cleans the text for reading aloud (flags URLs, long numbers, tables, code, IDs, emoji), alternates two voices, optionally writes emotion markup tuned to the chosen TTS model, then generates speech (ElevenLabs or Canopy Labs Orpheus via Groq / a local server), mixes with one of three sound packs and masters to −16 LUFS. Triggers when the user asks to "make a podcast from this", "turn this into an audio briefing", "read this as a news bulletin", wants a NotebookLM-style audio overview, or wants to set up podcast voices/providers.
allowed-tools: Bash, Read, Write, Edit
---

# podcast-briefing

Text → read-aloud-safe script → per-segment voice tracks → mixed, mastered `episode.mp3`.

CLI: `python3 ~/.claude/skills/podcast-briefing/scripts/podcast.py <command>` (below: `pb`).
Needs `ffmpeg`/`ffprobe`, Python `requests`. Keys: `ELEVENLABS_API_KEY`, `GROQ_API_KEY` — read from env,
then SOPS `~/.claude/skills/secrets.enc.yaml` (override: `PODCAST_SOPS_FILE`). Never print them.
User config: `~/.config/podcast-briefing/config.json` (`pb setup --show`).

## 0. Setup (first run, or "configure voices / provider / emotions")

Ask through **cenno** (fallback AskUserQuestion) — one question per decision:
1. Provider: `elevenlabs` (any language, best quality) or `orpheus` (English only; backend `groq` hosted, or `local` OpenAI-compatible server).
2. Voices A and B — offer `pb voices --provider X`; ElevenLabs accepts any voice ID.
3. Language (`en`, `ru`, …), target length (default 60–90 s), sound pack (`pb packs`: warm / glassy / cinematic — play `assets/packs/<p>/ident.mp3` if they want to hear them).
4. **Emotion support on/off.** On = every script written for the user gets emotion markup tuned to the chosen model (see §3).
5. **Mix style:** `segmented` (a sting between every turn, news-bulletin feel) or `live` (turns flow into each other,
   voices can cut in and react — conversation feel; see §3b).

Then: `pb setup --provider P --voice-a A --voice-b B --language xx --pack NAME --emotion on|off --mix segmented|live [--orpheus-backend groq|local] [--target 60-90]`
and verify with `pb setup --check`. If a voice is "in the public library", ask before
`pb setup --add-library-voice ID` (uses an account voice slot). Any other knob: `pb setup --set providers.elevenlabs.speed=1.12`.
Ask before changing voices the user chose. Warn if a voice isn't verified for the script language (accent).

## 1. Prep

Save the user's text to a file, then `pb prep input.md -o script.md` — strips markdown/links, splits on blank lines and
headings, alternates `## A` / `## B`, and prints a lint report.

## 2. Rewrite for the ear (lint only finds problems; the rewrite is Claude's)

Edit `script.md` until `pb lint script.md` has **0 errors**; fix warnings unless there's a reason not to.
- URL / e-mail → name the source in words ("on OpenAI's blog") or drop it. Never spell out links.
- Long or grouped numbers → round and say naturally ("about 1.2 million", "52 percent"). IDs, hashes, phone numbers → drop.
  Model names → write them as spoken ("Llama 3.1, 405 billion"); lint warns on dotted/hyphenated names.
- Tables / lists / code → one or two spoken sentences carrying the point.
- Citations [3], footnotes, emoji, arrows → drop. Split sentences over ~30 words. Expand symbols ("and", "percent").
- Structure: first segment opens with a one-line hook/greeting; one story or idea per segment (40–60 words);
  last segment ends with a short sign-off. Keep the user's facts — don't add claims. If the text is a news brief
  and claims look unverified, say so and offer to check sources before generating (generation costs money).
- Over the target length → cut words. Never fix length by speeding the voice up.

## 3. Emotion markup (only when emotion is on — config or `--emotion on`)

Run `pb emotion-guide` and write tags **from that list only** — it differs per model:
- ElevenLabs v3/v4: rich bracket tags, delivery tag at the start of a sentence, sounds where they happen.
- Orpheus on Groq: 1–2 word directions; text is chunked at ≤200 chars, so tag each sentence that needs it.
- Orpheus local (0.1): only sound tokens (laugh, sigh, …) — no delivery tags; convey mood with wording.
Write neutral lowercase tags (`[excited]`, `[laugh]`); the build converts them (`[laughs]`, `<laugh>`, …).
Dose: news → sparse (reactions, transitions, jokes); dialogue / NotebookLM-style banter → one tag every 1–2 sentences.
Lint errors on tags a model can't voice. With emotion off, tags are stripped automatically.

## 3b. Live mixing (when mix is `live` — config, front matter `mix: live`, or `--mix live`)

Write it like a conversation, not alternating monologues: shorter turns (15–40 words), the other voice
answering, asking, pushing back. Then add the overlap markup — sparingly, or it turns into noise:
- `## B -0.4` → B cuts in 0.4 s before A finishes (A's tail dips ~5 dB under B). Use where B *reacts*
  (an "oh wait", a joke landing, a quick question) — about one turn in three. Keep overlaps 0.2–0.8 s; lint warns past 1.5 s.
- `## A +0.8` → a deliberate pause (a beat before a punchline or a topic change).
- `{B: mm-hm}` inside A's turn → a short reaction by B laid over A just after that word. 1–4 words
  (`mm-hm`, `right`, `no way`, `[laugh]`), at most one per turn, after the first phrase — never at the very start.
  Each reaction is its own short TTS clip (costs a few credits; cached like segments).
- `## A sting` → a sting before this turn, for a real change of topic. Live mode has no stings otherwise.
The first segment always enters over the ident. A voice never reacts to itself (lint error). `--dry-run` shows
every turn's gap and each reaction with its position. Switching mode needs no new TTS: `pb remix OUT --mix live`.

## 4. Build

1. `pb build script.md -o OUT --dry-run` — shows rendered text per voice, chars (≈ ElevenLabs credits), estimated length.
2. `pb build script.md -o OUT` (overrides: `--provider`, `--pack`, `--emotion on|off`, `--mix segmented|live`). Unchanged segments are cached by hash —
   re-running after editing one segment regenerates only that one.
3. Over target → shorten the text and rebuild. Then `afplay OUT/episode.mp3` and give the full path.

Output: `OUT/episode.mp3`, `OUT/stems/{A,B,music}.wav` (per-voice tracks, same timing — the audiogram skill draws one waveform lane per voice from them), `OUT/voice/NN_X.(mp3|wav)` (+ `NNrJ_X` reactions) + rendered `.txt`, `OUT/script.md`, `OUT/manifest.json` (timeline, loudness).
Other pack without new TTS: `pb remix OUT --pack glassy`. New pack: `pb pack-new NAME --prompt "…"` (ElevenLabs music,
auto-cut into ident / 3 stings / outro, saved to `~/.config/podcast-briefing/packs/`). Prompt tips: `references/providers.md`.

## Mix spec (scripts/mixer.py)

Ident 3.6 s (voice enters over its last 0.8 s) · stings 0.8 s, rotating 1→2→3 · outro ≤4.5 s · no music under speech ·
voices level-matched, head/tail silence trimmed · two-pass loudnorm −16 LUFS, true peak ≤ −1.5 dBTP before MP3 encode.
Live: default gap from `natural_gap()` (0.25 s base) · an overlapping turn starts ≥0.6 s after the previous one began ·
interrupted voice ducks to 0.55 over 150 ms · reactions −4 dB under the voice, 0.12 s after their word,
placed by character position (no word timestamps from Orpheus) · float premaster so crosstalk can't clip.

## Network & processes (what the code touches)

- HTTPS only to `api.elevenlabs.io` (TTS, voices, music, credits) and the configured Orpheus `base_url`
  (`api.groq.com` by default, or a local server). Nothing else is contacted; API responses are written only as audio files in `OUT/`.
- Subprocesses: `ffmpeg` / `ffprobe` (argument lists, no shell) and `sops -d --extract` for one named key, run with a minimal environment.
- Files: reads the input text, the bundled packs and `~/.config/podcast-briefing/`; writes `OUT/` and the user config.
