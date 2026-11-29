import pathlib, requests
import config

API = "https://api.elevenlabs.io"
TAG_MODELS = {"eleven_v3", "eleven_v4", "eleven_v4_turbo"}


class Provider:
    name = "elevenlabs"
    languages = None  # multilingual models

    def __init__(self, pcfg):
        self.c = pcfg
        key = config.get_secret("ELEVENLABS_API_KEY")
        if not key:
            raise SystemExit("ELEVENLABS_API_KEY not found (env, SOPS, or elevenlabs-tts/.env)")
        self.h = {"xi-api-key": key}
        self.tag_style = "elevenlabs" if self.c["model"] in TAG_MODELS else None

    def synth(self, text, voice, out_stem, language, emotion_on):
        settings = {k: self.c[k] for k in ("stability", "similarity_boost", "style", "speed")}
        if emotion_on and self.tag_style:
            settings.update(self.c.get("emotion_overrides", {}))
        r = requests.post(f"{API}/v1/text-to-speech/{voice}", headers=self.h, timeout=300,
                          params={"output_format": self.c["output_format"]},
                          json={"text": text, "model_id": self.c["model"], "language_code": language,
                                "voice_settings": settings})
        if r.status_code == 403 and "output_format" in r.text:
            raise SystemExit(f"{self.c['output_format']} needs a higher plan; set providers.elevenlabs.output_format "
                             "to mp3_44100_128 via `podcast.py setup --set providers.elevenlabs.output_format=mp3_44100_128`")
        if not r.ok:
            raise SystemExit(f"ElevenLabs TTS {r.status_code}: {r.text[:300]}")
        out = pathlib.Path(f"{out_stem}.mp3"); out.write_bytes(r.content)
        return out

    def list_voices(self):
        r = requests.get(f"{API}/v2/voices", headers=self.h, params={"page_size": 100}, timeout=30)
        r.raise_for_status()
        return [(v["voice_id"], v["name"], f"{v.get('category','')} {(v.get('labels') or {}).get('language','')}".strip())
                for v in r.json().get("voices", [])]

    def check_voice(self, voice):
        r = requests.get(f"{API}/v1/voices/{voice}", headers=self.h, timeout=30)
        if r.ok:
            j = r.json(); langs = sorted({l.get("language") for l in j.get("verified_languages", []) if l.get("language")})
            return True, f"{j.get('name')} ({j.get('category')}; verified: {', '.join(langs) or 'n/a'})"
        shared = self.find_shared(voice)
        if shared:
            return False, (f"not in your account, but in the public library as '{shared['name']}'. "
                           f"Add it: podcast.py setup --add-library-voice {voice}")
        return False, f"voice {voice} not found ({r.status_code})"

    def find_shared(self, voice):
        r = requests.get(f"{API}/v1/shared-voices", headers=self.h, params={"search": voice, "page_size": 5}, timeout=30)
        return next((v for v in r.json().get("voices", []) if v.get("voice_id") == voice), None) if r.ok else None

    def add_library_voice(self, voice):
        v = self.find_shared(voice)
        if not v:
            raise SystemExit(f"{voice} is not in the public voice library")
        r = requests.post(f"{API}/v1/voices/add/{v['public_owner_id']}/{voice}", headers=self.h,
                          json={"new_name": v["name"]}, timeout=30)
        if not r.ok:
            raise SystemExit(f"add voice {r.status_code}: {r.text[:300]}")
        return v["name"]

    def credits(self):
        j = requests.get(f"{API}/v1/user/subscription", headers=self.h, timeout=30).json()
        return j.get("character_limit", 0) - j.get("character_count", 0)

    def music(self, prompt, ms, out):
        r = requests.post(f"{API}/v1/music", headers=self.h, timeout=300, params={"output_format": "mp3_44100_128"},
                          json={"prompt": prompt, "music_length_ms": int(ms), "force_instrumental": True})
        if not r.ok:
            raise SystemExit(f"ElevenLabs music {r.status_code}: {r.text[:300]}")
        pathlib.Path(out).write_bytes(r.content)
        return out
