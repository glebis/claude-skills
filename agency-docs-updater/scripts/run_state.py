#!/usr/bin/env python3
"""Run state + log for the agency-docs-updater pipeline: detect earlier runs, resume
from the step that failed or was interrupted, and keep an append-only log.

One run = one meeting: key `<DATE>-<slug>-<lab>` (e.g. 20261203-practicum-video-01).
Files: ${AGENCY_RUNS_DIR:-<skill>/runs}/<key>/state.json and run.log (JSONL).

  run_state.py start KEY [--video-name NAME] [--vault DIR] [--json]
      Opens or resumes a run. Probes the local video artifacts (a file that exists but
      has no moov atom = an encode or download that died) and prints the resume plan:
      steps done, steps interrupted/failed, the step to resume from.
  run_state.py step KEY STEP {started|done|failed|skipped} [--note TEXT] [--set k=v ...]
      Records a step transition; --set stores values (video_id, commit, …) for later steps.
  run_state.py get KEY VAR          print a stored value (empty + exit 1 if unset)
  run_state.py show KEY [--json]    current state
  run_state.py list                 recent runs with their resume point

Step order is STEPS below; SKILL.md names each step with these ids.
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
STEPS = [
    "transcript",     # Step 1
    "download",       # Step 2
    "edit_analyze",   # Step 3-pre
    "edit_apply",
    "upload",         # Step 3
    "verify",         # Step 3a
    "thumbnail",      # Step 3b
    "summary",        # Step 4
    "youtube_meta",   # Step 4b (title/description/tags + playlist)
    "mdx",            # Step 5
    "aggregations",   # Step 9 (before the commit when folded into it)
    "build",
    "commit",         # Step 6
    "deploy",         # Step 7
    "browser",        # Step 8
    "publish_flag",   # publication_status=published
    "announce",       # Step 10
    "zoom_delete",    # Step 3aa (after verify passes)
]
FINAL = {"done", "skipped"}


def runs_dir() -> Path:
    return Path(os.environ.get("AGENCY_RUNS_DIR", SKILL / "runs"))


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def paths(key):
    d = runs_dir() / key
    return d, d / "state.json", d / "run.log"


def load(key):
    d, sp, _ = paths(key)
    if sp.exists():
        return json.loads(sp.read_text())
    return {"key": key, "created": now(), "attempts": 0, "steps": {}, "vars": {}, "probes": {}}


def save(key, st):
    d, sp, _ = paths(key)
    d.mkdir(parents=True, exist_ok=True)
    st["updated"] = now()
    tmp = sp.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1))
    tmp.replace(sp)


def log(key, event, **kw):
    d, _, lp = paths(key)
    d.mkdir(parents=True, exist_ok=True)
    with lp.open("a") as f:
        f.write(json.dumps({"ts": now(), "event": event, **kw}, ensure_ascii=False) + "\n")


def probe_video(path) -> dict:
    """missing | empty | corrupt (no moov / unreadable) | ok, with duration."""
    p = Path(path)
    if not p.exists():
        return {"status": "missing"}
    if p.stat().st_size < 64 * 1024:
        return {"status": "empty", "bytes": p.stat().st_size}
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(p)], capture_output=True, text=True)
    try:
        dur = float(r.stdout.strip())
    except ValueError:
        return {"status": "corrupt", "bytes": p.stat().st_size,
                "error": (r.stderr.strip().splitlines() or ["unreadable"])[-1][:200]}
    return {"status": "ok", "duration": round(dur, 2), "bytes": p.stat().st_size}


def resume_point(st):
    """First step that is not done/skipped, plus the steps needing attention."""
    steps = st["steps"]
    attention = [(s, steps[s]["status"]) for s in STEPS
                 if s in steps and steps[s]["status"] in ("started", "failed")]
    for s in STEPS:
        if steps.get(s, {}).get("status") not in FINAL:
            return s, attention
    return None, attention


def apply_probes(st, video_name, vault):
    """Video files outlive the state (or predate it): trust the files, not the log.
    A corrupt or missing edited file reopens edit_apply even if the log says done."""
    if not video_name:
        return []
    notes = []
    raw = probe_video(Path(vault) / f"{video_name}.mp4")
    edited = probe_video(Path(vault) / f"{video_name}.edited.mp4")
    st["probes"] = {"raw": raw, "edited": edited, "at": now()}
    steps = st["steps"]
    verified = steps.get("verify", {}).get("status") == "done"   # files trashed on a pass
    if raw["status"] == "ok" and steps.get("download", {}).get("status") not in FINAL:
        steps["download"] = {"status": "done", "at": now(), "note": "found on disk"}
        notes.append(f"raw recording present ({raw['duration']:.0f}s) → download done")
    elif raw["status"] in ("corrupt", "empty") and not verified:
        steps["download"] = {"status": "failed", "at": now(), "note": f"raw file {raw['status']}"}
        notes.append(f"raw recording is {raw['status']} → redo download")
    if edited["status"] == "ok" and steps.get("edit_apply", {}).get("status") not in FINAL:
        steps["edit_apply"] = {"status": "done", "at": now(), "note": "found on disk"}
        notes.append(f"edited recording present ({edited['duration']:.0f}s) → edit_apply done")
    elif edited["status"] in ("corrupt", "empty") and not verified:
        steps["edit_apply"] = {"status": "failed", "at": now(),
                               "note": f"edited file {edited['status']}: {edited.get('error', '')}"}
        notes.append(f"edited recording is {edited['status']} (encode died, e.g. disk full) → redo edit_apply")
    elif edited["status"] == "missing" and steps.get("edit_apply", {}).get("status") == "done" \
            and steps.get("upload", {}).get("status") not in FINAL:
        steps["edit_apply"] = {"status": "failed", "at": now(), "note": "edited file vanished before upload"}
        notes.append("edited recording missing before upload → redo edit_apply")
    return notes


def fmt_plan(st, notes):
    nxt, attention = resume_point(st)
    lines = [f"run {st['key']} · attempt {st['attempts']} · state {paths(st['key'])[1]}"]
    done = [s for s in STEPS if st["steps"].get(s, {}).get("status") in FINAL]
    if done:
        lines.append("done:    " + ", ".join(done))
    for s, status in attention:
        n = st["steps"][s].get("note", "")
        lines.append(f"{'FAILED' if status == 'failed' else 'INTERRUPTED'}: {s}" + (f" — {n}" if n else ""))
    for n in notes:
        lines.append(f"probe:   {n}")
    if st["vars"]:
        lines.append("vars:    " + ", ".join(f"{k}={v}" for k, v in st["vars"].items()))
    lines.append(f"resume → {nxt}" if nxt else "all steps done — nothing to resume")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("start"); a.add_argument("key")
    a.add_argument("--video-name"); a.add_argument("--vault", default=os.environ.get(
        "VAULT_DIR", str(Path.home() / "Brains/brain")))
    a.add_argument("--json", action="store_true")
    b = sub.add_parser("step"); b.add_argument("key"); b.add_argument("step", choices=STEPS)
    b.add_argument("status", choices=["started", "done", "failed", "skipped"])
    b.add_argument("--note", default=""); b.add_argument("--set", action="append", default=[])
    g = sub.add_parser("get"); g.add_argument("key"); g.add_argument("var")
    s = sub.add_parser("show"); s.add_argument("key"); s.add_argument("--json", action="store_true")
    sub.add_parser("list")
    args = ap.parse_args()

    if args.cmd == "list":
        root = runs_dir()
        for d in sorted(root.glob("*/state.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
            st = json.loads(d.read_text())
            nxt, att = resume_point(st)
            flag = " ⚠ " + ",".join(f"{s}:{x}" for s, x in att) if att else ""
            print(f"{st['key']:45} {st.get('updated', '')[:16]}  next={nxt or 'complete'}{flag}")
        return 0

    st = load(args.key)
    if args.cmd == "start":
        resumed = st["attempts"] > 0 or bool(st["steps"])
        st["attempts"] += 1
        # A step still "started" from an earlier attempt never finished: the session died.
        for name, rec in st["steps"].items():
            if rec["status"] == "started":
                rec["note"] = (rec.get("note", "") + " · interrupted (previous attempt ended mid-step)").strip(" ·")
        if args.video_name:
            st["vars"].setdefault("video_name", args.video_name)
        notes = apply_probes(st, args.video_name or st["vars"].get("video_name"), args.vault)
        save(args.key, st)
        nxt, att = resume_point(st)
        log(args.key, "start", attempt=st["attempts"], resumed=resumed, resume_from=nxt,
            attention=att, probes=notes)
        if args.json:
            print(json.dumps({"key": args.key, "resumed": resumed, "resume_from": nxt,
                              "attention": att, "probes": notes, "vars": st["vars"]}, ensure_ascii=False))
        else:
            print(("RESUMING earlier run\n" if resumed else "new run\n") + fmt_plan(st, notes))
        return 0

    if args.cmd == "step":
        rec = {"status": args.status, "at": now()}
        if args.note:
            rec["note"] = args.note
        prev = st["steps"].get(args.step, {})
        if args.status == "started" and prev.get("status") == "started":
            rec["note"] = (args.note + " · restarted").strip(" ·")
        st["steps"][args.step] = rec
        for kv in args.set:
            k, _, v = kv.partition("=")
            st["vars"][k] = v
        save(args.key, st)
        log(args.key, "step", step=args.step, status=args.status, note=args.note,
            set=dict(kv.partition("=")[::2] for kv in args.set))
        return 0

    if args.cmd == "get":
        v = st["vars"].get(args.var)
        print(v or "")
        return 0 if v else 1

    if args.cmd == "show":
        print(json.dumps(st, ensure_ascii=False, indent=1) if args.json else fmt_plan(st, []))
        return 0


if __name__ == "__main__":
    sys.exit(main())
