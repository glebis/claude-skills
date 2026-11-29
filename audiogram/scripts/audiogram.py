#!/usr/bin/env python3
"""audiogram — podcast audio -> social video with a waveform per voice and optional word-by-word captions.

  audiogram.py render SRC -o OUT.mp4 [--format 9x16|1x1|16x9] [--theme night|paper|ocean]
                      [--captions on|off] [--timing script|whisper] [--language xx]
                      [--title T] [--eyebrow E] [--footer F] [--names A=Daniel,B=Autumn]
                      [--overview on|off] [--safe on|off]
                      [--start S] [--end E] [--fps 30] [--jobs N] [--font PATH]
  audiogram.py still  SRC -o frame.png --at SECONDS [--guides] [same look options]   # check the look, no encode
  audiogram.py words  SRC [--timing …]                                    # print caption timing as JSON

SRC is a podcast-briefing episode folder (manifest.json + stems/ → one lane per voice) or any audio file
(one lane; captions need --timing whisper).
"""
import argparse, json, pathlib, sys, time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import audio, captions, render  # noqa: E402


def parse_names(s):
    return dict(kv.split("=", 1) for kv in s.split(",")) if s else {}


def caption_words(src, timing, language, cache_dir):
    man = src["manifest"]
    script = captions.words_from_manifest(man, src["dir"]) if man else []
    if timing == "script":
        if not man:
            sys.exit("a plain audio file has no script — use --timing whisper, or --captions off")
        return script
    cache = pathlib.Path(cache_dir) / f".{pathlib.Path(src['audio']).stem}.whisper.json"
    asr = captions.whisper_words(src["audio"], language or (man or {}).get("language"), cache)
    if not man:
        ids = [t["id"] for t in src["tracks"]]
        return [{**w, "speaker": ids[0], "kind": "main"} for w in asr]
    main = captions.align([w for w in script if w["kind"] == "main"], asr)
    return sorted(main + [w for w in script if w["kind"] != "main"], key=lambda w: w["start"])


def build_scene(a, out_dir):
    src = audio.load_source(a.src, parse_names(a.names))
    words = caption_words(src, a.timing, a.language, out_dir) if a.captions == "on" else []
    lv = audio.levels(src["tracks"], render.HOP)
    eyebrow = a.eyebrow if a.eyebrow is not None else ("Podcast" if src["manifest"] else "")
    scene = render.Scene(src, lv, words, fmt=a.format, theme=a.theme, show_captions=a.captions == "on",
                         title=a.title if a.title is not None else src["title"], eyebrow=eyebrow,
                         footer=a.footer or "", font_path=a.font, overview=a.overview == "on",
                         safe=a.safe == "on")
    return src, scene


def cmd_render(a):
    out = pathlib.Path(a.output); out.parent.mkdir(parents=True, exist_ok=True)
    src, scene = build_scene(a, out.parent)
    end = a.end or src["duration"]
    t0 = time.time()
    render.encode(scene, src["audio"], out, fps=a.fps, start=a.start, end=end, jobs=a.jobs)
    print(f"{out}\n{scene.W}x{scene.H} · {a.fps} fps · {end - a.start:.1f}s · "
          f"{len(src['tracks'])} lane(s) · captions {'on' if scene.show_captions else 'off'} · "
          f"rendered in {time.time() - t0:.0f}s")


def cmd_still(a):
    out = pathlib.Path(a.output); out.parent.mkdir(parents=True, exist_ok=True)
    _, scene = build_scene(a, out.parent)
    im = scene.frame(a.at)
    (scene.guides(im) if a.guides else im).save(out); print(out)


def cmd_words(a):
    src = audio.load_source(a.src, parse_names(a.names))
    print(json.dumps(caption_words(src, a.timing, a.language, pathlib.Path(a.src).parent), indent=1,
                     ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)

    def look(s):
        s.add_argument("src")
        s.add_argument("--format", choices=list(render.FORMATS), default="9x16")
        s.add_argument("--theme", choices=list(render.THEMES), default="night")
        s.add_argument("--captions", choices=["on", "off"], default="on")
        s.add_argument("--timing", choices=["script", "whisper"], default="script")
        s.add_argument("--language")
        s.add_argument("--title"); s.add_argument("--eyebrow"); s.add_argument("--footer")
        s.add_argument("--names", help="A=Daniel,B=Autumn"); s.add_argument("--font")
        s.add_argument("--overview", choices=["on", "off"], default="off",
                       help="whole-episode mini waveform per voice with a playhead (replaces the progress bar)")
        s.add_argument("--safe", choices=["on", "off"], default="on",
                       help="keep everything clear of Reels/TikTok/Shorts UI (9x16); off = plain margins")

    s = sp.add_parser("render"); s.set_defaults(f=cmd_render); look(s)
    s.add_argument("-o", "--output", required=True)
    s.add_argument("--start", type=float, default=0.0); s.add_argument("--end", type=float)
    s.add_argument("--fps", type=int, default=30); s.add_argument("--jobs", type=int)

    s = sp.add_parser("still"); s.set_defaults(f=cmd_still); look(s)
    s.add_argument("-o", "--output", required=True); s.add_argument("--at", type=float, required=True)
    s.add_argument("--guides", action="store_true", help="tint the areas platform UI covers")

    s = sp.add_parser("words"); s.set_defaults(f=cmd_words)
    s.add_argument("src"); s.add_argument("--timing", choices=["script", "whisper"], default="script")
    s.add_argument("--language"); s.add_argument("--names")

    a = ap.parse_args()
    if a.cmd == "render" and a.timing == "whisper" and a.captions == "off":
        a.timing = "script"
    a.f(a)


if __name__ == "__main__":
    main()
