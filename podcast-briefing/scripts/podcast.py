#!/usr/bin/env python3
"""podcast-briefing — text -> read-aloud-safe script -> multi-voice podcast MP3.

  podcast.py setup [--provider P] [--voice-a ID] [--voice-b ID] [--language xx] [--pack NAME]
                   [--emotion on|off] [--mix segmented|live] [--orpheus-backend groq|local] [--target 60-90]
                   [--set dotted.key=value] [--add-library-voice ID] [--check] [--show]
  podcast.py voices [--provider P]
  podcast.py emotion-guide [--provider P]
  podcast.py prep INPUT -o script.md [--language xx] [--title T]
  podcast.py lint script.md [--provider P] [--emotion on|off] [--mix segmented|live] [--json]
  podcast.py build script.md -o OUTDIR [--provider P] [--pack NAME] [--emotion on|off]
                   [--mix segmented|live] [--dry-run] [--force]
  podcast.py remix OUTDIR [--pack NAME] [--mix segmented|live]   # re-mix existing tracks, no TTS calls
  podcast.py packs
  podcast.py pack-new NAME --prompt "…" [--seconds 10] [--bpm 140]
"""
import argparse, hashlib, json, pathlib, shutil, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import config, emotion, mixer, providers, textprep  # noqa: E402


MIX_MODES = ["segmented", "live"]


def onoff(v):
    return None if v is None else v == "on"


def effective(args):
    cfg = config.load()
    if getattr(args, "provider", None):
        cfg["provider"] = args.provider
    if getattr(args, "emotion", None) is not None:
        cfg["emotion"] = onoff(args.emotion)
    if getattr(args, "pack", None):
        cfg["pack"] = args.pack
    if getattr(args, "mix", None):
        cfg["mix"] = args.mix
    return cfg


def tag_style_for(cfg):
    """Tag style without needing API keys (used by lint / emotion-guide)."""
    p = cfg["providers"][cfg["provider"]]
    if cfg["provider"] == "elevenlabs":
        return "elevenlabs" if p["model"] in {"eleven_v3", "eleven_v4", "eleven_v4_turbo"} else None
    return p["backends"][p["backend"]]["tag_style"]


# ---------------- commands ----------------
def cmd_setup(a):
    cfg = config.load()
    prov = a.provider or cfg["provider"]
    upd = {}
    if a.provider: upd["provider"] = a.provider
    if a.language: upd["language"] = a.language
    if a.pack:
        config.pack_dir(a.pack); upd["pack"] = a.pack
    if a.emotion: upd["emotion"] = a.emotion == "on"
    if a.mix: upd["mix"] = a.mix
    if a.target:
        lo, hi = map(int, a.target.split("-")); upd["target_seconds"] = [lo, hi]
    voices = {k: v for k, v in (("A", a.voice_a), ("B", a.voice_b)) if v}
    if voices: upd.setdefault("providers", {})[prov] = {"voices": voices}
    if a.orpheus_backend:
        upd.setdefault("providers", {}).setdefault("orpheus", {})["backend"] = a.orpheus_backend
    for kv in a.set or []:
        key, val = kv.split("=", 1)
        try: val = json.loads(val)
        except json.JSONDecodeError: pass
        node = upd
        *path, last = key.split(".")
        for k in path: node = node.setdefault(k, {})
        node[last] = val
    if upd:
        print("saved", config.save_user(upd))
    cfg = config.load()
    if a.add_library_voice:
        p = providers.get("elevenlabs", cfg)
        print("added to your ElevenLabs voices:", p.add_library_voice(a.add_library_voice))
    if a.show or not (upd or a.check or a.add_library_voice):
        print(json.dumps(cfg, indent=2, ensure_ascii=False))
    if a.check:
        p = providers.get(cfg["provider"], cfg)
        print(f"provider {cfg['provider']}  language {cfg['language']}  pack {cfg['pack']}  "
              f"mix {cfg['mix']}  emotion {'on' if cfg['emotion'] else 'off'}  tag style {p.tag_style or 'none'}")
        if p.languages and cfg["language"] not in p.languages:
            print(f"  ! {cfg['provider']} supports {p.languages}, config language is {cfg['language']}")
        ok_all = True
        for spk, vid in cfg["providers"][cfg["provider"]]["voices"].items():
            ok, msg = p.check_voice(vid); ok_all &= ok
            print(f"  voice {spk}: {vid}  {'OK' if ok else 'PROBLEM'} — {msg}")
        if cfg["emotion"] and not p.tag_style:
            print("  ! emotion is on but this model has no tag support — tags will be stripped")
        sys.exit(0 if ok_all else 1)


def cmd_voices(a):
    cfg = effective(a)
    for vid, name, note in providers.get(cfg["provider"], cfg).list_voices():
        print(f"{vid:24s} {name:32s} {note}")


def cmd_emotion_guide(a):
    cfg = effective(a)
    st = tag_style_for(cfg)
    if not st:
        print(f"{cfg['provider']} with model {cfg['providers'][cfg['provider']].get('model')} has no tag support; "
              "write untagged text (or switch to eleven_v4 / orpheus)."); return
    print(emotion.guide_text(st))
    if not cfg["emotion"]:
        print("\n(note: emotion is OFF in config — tags would be stripped; enable with --emotion on)")


def cmd_prep(a):
    cfg = config.load()
    raw = pathlib.Path(a.input).read_text() if a.input != "-" else sys.stdin.read()
    out = textprep.prep(raw, language=a.language or cfg["language"], title=a.title or "Briefing")
    pathlib.Path(a.output).write_text(out)
    print("wrote", a.output)
    _print_lint(*textprep.lint(out, cfg, tag_style_for(cfg), cfg["emotion"]))


def _print_lint(issues, stats, as_json=False):
    if as_json:
        print(json.dumps({"issues": issues, "stats": stats}, indent=2, ensure_ascii=False)); return
    for i in issues:
        where = f"seg {i['seg']}" if i["seg"] else "script"
        print(f"{i['severity']:7s} {where:7s} {i['code']:15s} {i['msg']}" + (f"  «{i['match']}»" if i["match"] else ""))
    print(f"-- {stats['segments']} segments, {stats['words']} words, ~{stats['estimated_seconds']}s "
          f"(target {stats['target'][0]}–{stats['target'][1]}s, {stats['language']}); "
          f"{sum(i['severity'] == 'error' for i in issues)} errors, {sum(i['severity'] == 'warning' for i in issues)} warnings")


def cmd_lint(a):
    cfg = effective(a)
    issues, stats = textprep.lint(pathlib.Path(a.script).read_text(), cfg, tag_style_for(cfg), cfg["emotion"])
    _print_lint(issues, stats, a.json)
    sys.exit(1 if any(i["severity"] == "error" for i in issues) else 0)


def _hash(*parts):
    return hashlib.sha1("\x1f".join(map(str, parts)).encode()).hexdigest()[:12]


def cmd_build(a):
    cfg = effective(a)
    src = pathlib.Path(a.script); text = src.read_text()
    meta, segs = textprep.parse_script(text)
    lang = meta.get("language", cfg["language"])
    if not getattr(a, "mix", None) and meta.get("mix"):
        cfg["mix"] = meta["mix"]                     # front matter beats config, --mix beats both
    issues, stats = textprep.lint(text, cfg, tag_style_for(cfg), cfg["emotion"])
    errors = [i for i in issues if i["severity"] == "error"]
    if errors and not a.force:
        _print_lint(issues, stats); sys.exit("lint errors — fix the script (or pass --force)")
    pcfg = cfg["providers"][cfg["provider"]]
    missing = sorted(({s["speaker"] for s in segs} | {o["speaker"] for s in segs for o in s["overlays"]})
                     - set(pcfg["voices"]))
    if missing:
        sys.exit(f"no voice configured for speaker(s) {missing} — podcast.py setup --set providers.{cfg['provider']}.voices.X=ID")
    out = pathlib.Path(a.output); (out / "voice").mkdir(parents=True, exist_ok=True)
    pack = config.pack_dir(cfg["pack"])
    manifest_p = out / "manifest.json"
    old = json.loads(manifest_p.read_text()) if manifest_p.exists() else {}
    old_hash = {m["file"]: m["hash"] for s in old.get("segments", []) for m in [s, *s.get("overlays", [])]}

    prov = None if a.dry_run else providers.get(cfg["provider"], cfg)
    style = tag_style_for(cfg)
    rendered = [emotion.render(s["text"], style, cfg["emotion"]) for s in segs]
    r_rendered = [[emotion.render(o["text"], style, cfg["emotion"]) for o in s["overlays"]] for s in segs]
    chars = sum(map(len, rendered)) + sum(len(r) for rs in r_rendered for r in rs)
    n_react = sum(map(len, r_rendered))
    print(f"{cfg['provider']} · {lang} · pack {cfg['pack']} · mix {cfg['mix']} · emotion "
          f"{'on' if cfg['emotion'] else 'off'} ({style or 'no tags'}) · {len(segs)} segments"
          f"{f' + {n_react} reactions' if n_react else ''} · {chars} chars · ~{stats['estimated_seconds']}s")
    if a.dry_run:
        for i, (s, r, rs) in enumerate(zip(segs, rendered, r_rendered), 1):
            mods = " ".join(x for x in (f"{s['gap']:+g}s" if s["gap"] is not None else "",
                                        {True: "sting", False: "nosting"}.get(s["sting"], "")) if x)
            print(f"\n[{i:02d} {s['speaker']} → {pcfg['voices'][s['speaker']]}{'  ' + mods if mods else ''}]\n{r}")
            for o, ro in zip(s["overlays"], rs):
                print(f"   ↳ {o['speaker']} at {o['at']:.0%}: {ro}")
        return
    # cache key: provider settings minus the voice map (each segment's own voice is keyed separately,
    # so changing voice B never regenerates voice A's segments)
    settings = json.dumps({k: v for k, v in pcfg.items() if k != "voices"}, sort_keys=True)

    def job(speaker, r, stem):
        voice = pcfg["voices"][speaker]
        h = _hash(cfg["provider"], settings, voice, lang, r, cfg["emotion"])
        existing = next((p for p in (stem.with_suffix(".mp3"), stem.with_suffix(".wav")) if p.exists()), None)
        return {"speaker": speaker, "r": r, "voice": voice, "hash": h, "stem": stem,
                "cached": existing if existing and old_hash.get(existing.name) == h else None}

    plan = []
    for i, (s, r, rs) in enumerate(zip(segs, rendered, r_rendered), 1):
        main = job(s["speaker"], r, out / "voice" / f"{i:02d}_{s['speaker']}")
        reacts = [job(o["speaker"], ro, out / "voice" / f"{i:02d}r{j}_{o['speaker']}")
                  for j, (o, ro) in enumerate(zip(s["overlays"], rs), 1)]
        plan.append((s, main, reacts))
    todo = sum(len(jb["r"]) for _, m_, rs in plan for jb in [m_, *rs] if not jb["cached"])
    if cfg["provider"] == "elevenlabs" and todo:
        left = prov.credits()
        if todo > left:
            sys.exit(f"needs ~{todo} credits for uncached segments, {left} left")

    def run(jb):
        if jb["cached"]:
            f = jb["cached"]; print(f"  {f.name}: cached")
        else:
            f = prov.synth(jb["r"], jb["voice"], jb["stem"], lang, cfg["emotion"]); print(f"  {f.name}: generated")
        (out / "voice" / f"{jb['stem'].name}.txt").write_text(jb["r"] + "\n")
        return {"file": f.name, "speaker": jb["speaker"], "voice": jb["voice"], "hash": jb["hash"]}

    seg_meta = []
    for s, main, reacts in plan:
        seg_meta.append({**run(main), "gap": s["gap"], "sting": s["sting"],
                         "overlays": [{**run(jb), "at": o["at"]} for o, jb in zip(s["overlays"], reacts)]})
        # write the manifest after every segment: a failure later keeps what was already paid for
        keep = [m for m in old.get("segments", []) if m["file"] not in {x["file"] for x in seg_meta}]
        manifest_p.write_text(json.dumps({**old, "segments": seg_meta + keep}, indent=2, ensure_ascii=False))

    shutil.copy(src, out / "script.md")
    _finish(out, cfg, seg_meta, lang)


def _turns(out, seg_meta):
    """Manifest segments -> mixer turns (absolute paths; older manifests have no gap/sting/overlays)."""
    v = out / "voice"
    return [{"file": v / s["file"], "speaker": s["speaker"], "gap": s.get("gap"), "sting": s.get("sting"),
             "text": (v / (pathlib.Path(s["file"]).stem + ".txt")).read_text().strip()
             if (v / (pathlib.Path(s["file"]).stem + ".txt")).exists() else "",
             "overlays": [{"file": v / o["file"], "speaker": o["speaker"], "at": o["at"]}
                          for o in s.get("overlays", [])]} for s in seg_meta]


def _finish(out, cfg, seg_meta, lang):
    ep = out / "episode.mp3"
    timeline = mixer.mix(_turns(out, seg_meta), config.pack_dir(cfg["pack"]), ep, out / ".work", cfg["mix"],
                         stems_dir=out / "stems")
    stems = {p.stem: f"stems/{p.name}" for p in sorted((out / "stems").glob("*.wav"))}
    shutil.rmtree(out / ".work", ignore_errors=True)
    m, d = mixer.measure(ep), mixer.dur(ep)
    lo, hi = cfg["target_seconds"]
    (out / "manifest.json").write_text(json.dumps({
        "provider": cfg["provider"], "language": lang, "pack": cfg["pack"], "emotion": cfg["emotion"],
        "mix": cfg["mix"], "segments": seg_meta, "timeline": timeline, "stems": stems, "duration": round(d, 2), **m},
        indent=2, ensure_ascii=False))
    print(f"\n{ep}\n{d:.1f}s · {m['lufs']:.1f} LUFS · true peak {m['true_peak']:.1f} dBTP")
    if d > hi:
        print(f"! {d:.0f}s is over the {hi}s target — shorten the text (don't speed the voice up)")
    elif d < lo:
        print(f"note: {d:.0f}s is under the {lo}s target")


def cmd_remix(a):
    out = pathlib.Path(a.outdir); man = json.loads((out / "manifest.json").read_text())
    cfg = config.load(); cfg.update({k: man[k] for k in ("provider", "pack", "emotion")})
    cfg["mix"] = a.mix or man.get("mix", "segmented")
    if a.pack: cfg["pack"] = a.pack
    _finish(out, cfg, man["segments"], man["language"])


def cmd_packs(a):
    cur = config.load()["pack"]
    for n in config.list_packs():
        d = config.pack_dir(n); p = d / "prompt.txt"
        print(f"{'*' if n == cur else ' '} {n:12s} {d}\n    {p.read_text().strip()[:110] + '…' if p.exists() else ''}")


def cmd_pack_new(a):
    cfg = config.load()
    d = config.USER_PACKS / a.name
    if d.exists() and not a.overwrite:
        sys.exit(f"{d} exists (use --overwrite)")
    d.mkdir(parents=True, exist_ok=True)
    el = providers.get("elevenlabs", cfg)
    theme = d / "theme.mp3"
    el.music(a.prompt, a.seconds * 1000, theme)
    (d / "prompt.txt").write_text(a.prompt + "\n")
    cuts = mixer.cut_pack(theme, d, bpm=a.bpm)
    print(json.dumps(cuts, indent=1)); print("pack ready:", d)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    prov_choices = list(providers.REGISTRY)

    s = sp.add_parser("setup"); s.set_defaults(f=cmd_setup)
    s.add_argument("--provider", choices=prov_choices); s.add_argument("--voice-a"); s.add_argument("--voice-b")
    s.add_argument("--language"); s.add_argument("--pack"); s.add_argument("--emotion", choices=["on", "off"])
    s.add_argument("--orpheus-backend", choices=["groq", "local"]); s.add_argument("--target")
    s.add_argument("--mix", choices=MIX_MODES)
    s.add_argument("--set", action="append"); s.add_argument("--add-library-voice")
    s.add_argument("--check", action="store_true"); s.add_argument("--show", action="store_true")

    for name, fn in (("voices", cmd_voices), ("emotion-guide", cmd_emotion_guide)):
        s = sp.add_parser(name); s.set_defaults(f=fn); s.add_argument("--provider", choices=prov_choices)

    s = sp.add_parser("prep"); s.set_defaults(f=cmd_prep)
    s.add_argument("input"); s.add_argument("-o", "--output", required=True)
    s.add_argument("--language"); s.add_argument("--title")

    s = sp.add_parser("lint"); s.set_defaults(f=cmd_lint)
    s.add_argument("script"); s.add_argument("--provider", choices=prov_choices)
    s.add_argument("--emotion", choices=["on", "off"]); s.add_argument("--json", action="store_true")
    s.add_argument("--mix", choices=MIX_MODES)

    s = sp.add_parser("build"); s.set_defaults(f=cmd_build)
    s.add_argument("script"); s.add_argument("-o", "--output", required=True)
    s.add_argument("--provider", choices=prov_choices); s.add_argument("--pack")
    s.add_argument("--emotion", choices=["on", "off"]); s.add_argument("--mix", choices=MIX_MODES)
    s.add_argument("--dry-run", action="store_true"); s.add_argument("--force", action="store_true")

    s = sp.add_parser("remix"); s.set_defaults(f=cmd_remix); s.add_argument("outdir"); s.add_argument("--pack")
    s.add_argument("--mix", choices=MIX_MODES)
    s = sp.add_parser("packs"); s.set_defaults(f=cmd_packs)
    s = sp.add_parser("pack-new"); s.set_defaults(f=cmd_pack_new)
    s.add_argument("name"); s.add_argument("--prompt", required=True)
    s.add_argument("--seconds", type=int, default=10); s.add_argument("--bpm", type=int, default=140)
    s.add_argument("--overwrite", action="store_true")

    a = ap.parse_args(); a.f(a)


if __name__ == "__main__":
    main()
