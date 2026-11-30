#!/usr/bin/env python3
"""
Sync the Wispr Flow dictionary to two git repos.

  private repo  (default ~/ai_projects/wispr-config)          full export, incl. snippets
  team repo     (default ~/ai_projects/wispr-team-dictionary)  filtered: shareable entries only

Read-only against the Wispr DB, so it is safe while Wispr Flow is running.
Commits only when the entries actually changed (exported_at is ignored),
then pushes. Use --dry-run to preview what would go to the team file.

Usage:
  python3 sync_dictionary.py                 # export, filter, commit, push
  python3 sync_dictionary.py --dry-run       # show team diff, write nothing
  python3 sync_dictionary.py --no-push       # commit locally only
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DICT_SCRIPT = os.path.join(HERE, "wispr_dictionary.py")
PRIVATE_REPO = os.path.expanduser("~/ai_projects/wispr-config")
TEAM_REPO = os.path.expanduser("~/ai_projects/wispr-team-dictionary")

# Personal data that must never leave the private repo, whatever is_shareable() says.
SENSITIVE = re.compile(
    r"https?://|www\.|@[\w-]+\.\w"       # URLs, emails
    r"|\+?\d[\d\s-]{6,}\d"               # phone / VAT / account-like digit runs
    r"|\b[A-Z]{2}\d{8,12}\b"             # EU VAT IDs (e.g. DE123456789)
)


def is_sensitive(entry):
    if entry.get("is_snippet"):
        return True
    text = f"{entry.get('phrase', '')} {entry.get('replacement', '')}"
    return bool(SENSITIVE.search(text))


def is_shareable(entry, personal_terms):
    """Judgment call: should this (already non-sensitive) entry go to the team?

    entry keys: phrase, replacement (optional), manual (True if you added it by hand;
    absent = auto-learned by Wispr from your corrections), frequency (optional).
    personal_terms: lowercase strings from team-exclude.txt in the private repo
    (names of people, private projects, etc.).
    """
    text = f"{entry.get('phrase', '')} {entry.get('replacement', '')}".lower()
    # People's names, private projects etc. listed in team-exclude.txt
    if any(term in text for term in personal_terms):
        return False
    # Hand-added entries are deliberate -> share them.
    if entry.get("manual"):
        return True
    # Auto-learned entries reflect one speaker's corrections; share only the
    # ones that proved themselves (used at least twice).
    return (entry.get("frequency") or 0) >= 2


def load_personal_terms():
    path = os.path.join(PRIVATE_REPO, "team-exclude.txt")
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as f:
        return {l.strip().lower() for l in f if l.strip() and not l.startswith("#")}


def export_full():
    tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False).name
    subprocess.run([sys.executable, DICT_SCRIPT, "export", "--output", tmp],
                   check=True, stdout=subprocess.DEVNULL)
    with open(tmp, encoding="utf-8") as f:
        data = json.load(f)
    os.unlink(tmp)
    return data


def read_entries(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("entries", [])
    except (OSError, ValueError):
        return None


def write_if_changed(path, data):
    if read_entries(path) == data["entries"]:
        return False
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return True


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True,
                          capture_output=True, text=True).stdout


def commit_and_push(repo, files, message, push):
    git(repo, "add", "--", *files)
    if not git(repo, "diff", "--cached", "--name-only").strip():
        return "unchanged"
    git(repo, "commit", "-m", message)
    if push:
        git(repo, "push", "-q")
        return "committed + pushed"
    return "committed"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-push", action="store_true")
    args = ap.parse_args()

    full = export_full()
    personal = load_personal_terms()
    team_entries = []
    for e in full["entries"]:
        if is_sensitive(e) or not is_shareable(e, personal):
            continue
        # frequency is personal usage data and makes noisy diffs
        team_entries.append({k: v for k, v in e.items() if k != "frequency"})
    team = {"version": 1, "exported_at": full["exported_at"],
            "count": len(team_entries), "entries": team_entries}

    if args.dry_run:
        print(f"Full: {full['count']} entries -> team: {team['count']} entries")
        for e in team_entries:
            r = e.get("replacement")
            print(f"  {e['phrase']}" + (f" -> {r}" if r and r != e["phrase"] else ""))
        return

    for repo in (PRIVATE_REPO, TEAM_REPO):
        if not os.path.isdir(os.path.join(repo, ".git")):
            sys.exit(f"Error: {repo} is not a git clone")
        shutil.copy2(DICT_SCRIPT, os.path.join(repo, "wispr_dictionary.py"))

    write_if_changed(os.path.join(PRIVATE_REPO, "dictionary.json"), full)
    write_if_changed(os.path.join(TEAM_REPO, "team.json"), team)

    msg = lambda n: f"Sync dictionary ({n} entries)"
    push = not args.no_push
    print("private:", commit_and_push(PRIVATE_REPO, ["dictionary.json", "wispr_dictionary.py"],
                                      msg(full["count"]), push))
    print("team:   ", commit_and_push(TEAM_REPO, ["team.json", "wispr_dictionary.py"],
                                      msg(team["count"]), push))


if __name__ == "__main__":
    main()
