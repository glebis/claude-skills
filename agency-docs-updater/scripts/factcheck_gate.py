#!/usr/bin/env python3
"""Decide whether Step 4 runs the claude-code-guide fact-check.

Run it only when Claude is the SUBJECT of the meeting (title / lab slug name Claude,
Claude Code, Anthropic, MCP…) or Claude is USED EXTENSIVELY (mention density). An
explicit user argument always wins: `factcheck` forces it, `no-factcheck` (or
"do not run claude-code-guide") skips it.

  factcheck_gate.py TRANSCRIPT [--title T] [--slug S] [--force yes|no] [--json]
  exit 0 = run the fact-check, exit 3 = skip

Calibration (2026 transcripts, hits per 1k words): GDD 1.1 (skip); Claude Code Lab 3.3,
GDA advanced 4.0, practicum-video 4.2 (run).
"""
import argparse
import json
import re
import sys
from pathlib import Path

SUBJECT = re.compile(r"(?i)claude|anthropic|клод|\bmcp\b|agent sdk")
MENTION = re.compile(r"(?i)\b(claude|anthropic|opus|sonnet|haiku|fable)\b"
                     r"|клод|клауд|клоуд|клот\b|кладкод|кодкод|антропик|опус")
PER_1K = 3.0      # mentions per 1000 words
ABSOLUTE = 40     # or this many in total


def body(text):
    """Drop YAML frontmatter so the title isn't counted as usage."""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4:]
    return text


def decide(text, title="", slug="", force=None):
    if force in ("yes", "no"):
        return force == "yes", f"forced by user ({force})", {}
    words = max(1, len(body(text).split()))
    hits = len(MENTION.findall(body(text)))
    per_1k = 1000 * hits / words
    stats = {"words": words, "hits": hits, "per_1k": round(per_1k, 2)}
    if SUBJECT.search(f"{title} {slug}"):
        return True, f"Claude is the subject ({(title or slug)!r})", stats
    if per_1k >= PER_1K or hits >= ABSOLUTE:
        return True, f"Claude used extensively ({hits} mentions, {per_1k:.1f}/1k words)", stats
    return False, f"Claude not central ({hits} mentions, {per_1k:.1f}/1k words)", stats


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transcript")
    ap.add_argument("--title", default="")
    ap.add_argument("--slug", default="")
    ap.add_argument("--force", choices=["yes", "no"])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    text = Path(a.transcript).read_text()
    title = a.title
    if not title:
        m = re.search(r'^title:\s*"?(.+?)"?\s*$', text, re.M)
        title = m.group(1) if m else ""
    run, why, stats = decide(text, title, a.slug, a.force)
    if a.json:
        print(json.dumps({"run": run, "reason": why, **stats}, ensure_ascii=False))
    else:
        print(("RUN  " if run else "SKIP ") + why)
    return 0 if run else 3


if __name__ == "__main__":
    sys.exit(main())
