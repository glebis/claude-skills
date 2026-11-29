"""Canopy Labs Orpheus via any OpenAI-compatible /audio/speech endpoint.

Backends (config providers.orpheus.backends):
  groq  – hosted canopylabs/orpheus-v1-english; [direction] tags; 200 chars/request; WAV only.
  local – self-hosted Orpheus 0.1 (e.g. Orpheus-FastAPI); <laugh>-style tokens.
"""
import pathlib, re, subprocess, tempfile, requests
import config, emotion

GROQ_VOICES = [("autumn", "Autumn", "female"), ("diana", "Diana", "female"), ("hannah", "Hannah", "female"),
               ("austin", "Austin", "male"), ("daniel", "Daniel", "male"), ("troy", "Troy", "male")]
LOCAL_VOICES = [(v, v.title(), "orpheus 0.1") for v in ("tara", "leah", "jess", "leo", "dan", "mia", "zac", "zoe")]


def chunk(text, limit):
    """Split at sentence ends, then commas, never mid-word; keep a leading tag with its phrase."""
    if len(text) <= limit:
        return [text]
    parts, out, cur = re.split(r"(?<=[.!?…;])\s+", text), [], ""
    for p in parts:
        while len(p) > limit:  # very long sentence: break at commas/spaces
            cut = max(p.rfind(", ", 0, limit), p.rfind(" ", 0, limit))
            cut = cut if cut > limit // 3 else limit
            piece, p = p[:cut + 1].strip(), p[cut + 1:].strip()
            if cur:
                out.append(cur); cur = ""
            out.append(piece)
        if len(cur) + len(p) + 1 <= limit:
            cur = f"{cur} {p}".strip()
        else:
            out.append(cur); cur = p
    if cur:
        out.append(cur)
    merged = []
    for c in out:  # a chunk with only a tag carries no speech: glue it to the next one
        if merged and not emotion.strip(merged[-1]):
            merged[-1] = f"{merged[-1]} {c}"
        else:
            merged.append(c)
    return [c for c in merged if emotion.strip(c)]


class Provider:
    name = "orpheus"

    def __init__(self, pcfg):
        self.c = pcfg
        self.backend = pcfg["backend"]
        self.b = pcfg["backends"][self.backend]
        self.tag_style = self.b["tag_style"]
        self.languages = self.b.get("languages")
        self.key = config.get_secret(self.b["key_name"]) if self.b.get("key_name") else None
        if self.b.get("key_name") and not self.key:
            raise SystemExit(f"{self.b['key_name']} not found (env or SOPS)")

    def _speech(self, text, voice, out):
        h = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        r = requests.post(f"{self.b['base_url'].rstrip('/')}/audio/speech", headers=h, timeout=180,
                          json={"model": self.b["model"], "input": text, "voice": voice, "response_format": "wav"})
        if not r.ok:
            raise SystemExit(f"Orpheus ({self.backend}) {r.status_code}: {r.text[:300]}")
        pathlib.Path(out).write_bytes(r.content)

    def synth(self, text, voice, out_stem, language, emotion_on):
        if self.languages and language not in self.languages:
            raise SystemExit(f"Orpheus/{self.backend} supports {self.languages}, script language is '{language}'")
        pieces = chunk(text, self.b["max_chars"])
        out = pathlib.Path(f"{out_stem}.wav")
        if len(pieces) == 1:
            self._speech(pieces[0], voice, out); return out
        with tempfile.TemporaryDirectory() as td:
            files = []
            for i, p in enumerate(pieces):
                f = pathlib.Path(td) / f"{i:03d}.wav"; self._speech(p, voice, f); files.append(f)
            lst = pathlib.Path(td) / "list.txt"
            # 90 ms of silence between chunks keeps sentence rhythm natural
            subprocess.run(["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                            "-t", "0.09", str(pathlib.Path(td) / "gap.wav")], capture_output=True, check=True)
            lst.write_text("".join(f"file '{f}'\nfile '{pathlib.Path(td) / 'gap.wav'}'\n" for f in files))
            subprocess.run(["ffmpeg", "-hide_banner", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                            "-ar", "24000", "-ac", "1", str(out)], capture_output=True, check=True)
        return out

    def list_voices(self):
        return GROQ_VOICES if self.backend == "groq" else LOCAL_VOICES

    def check_voice(self, voice):
        known = {v[0] for v in self.list_voices()}
        if voice in known:
            return True, f"{voice} ({self.backend})"
        return (self.backend != "groq"), f"{voice} is not a known {self.backend} voice ({', '.join(sorted(known))})"
