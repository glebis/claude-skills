#!/usr/bin/env python3
"""Claude Code hooks for chrome-to-apple-passwords. Deterministic: no model in the loop.

  guard.py pre      PreToolUse. Denies Read/Grep/Edit/Write on password files and the work dir,
                    allows only plain pwmigrate.py calls when a Bash command touches them, and, while
                    password files exist, denies any other Bash command that isn't piped through
                    `redact`, naming the exact wrapped command to run instead.
  guard.py redact   stdin -> stdout filter that replaces every known password with [REDACTED].
  guard.py post     PostToolUse tripwire. If any known password still shows up in a tool result,
                    stops the session (continue: false) and names the affected hosts, never the value.

"Known passwords" = every password in the work dir's CSVs and in password exports in ~/Downloads.
Passwords shorter than MIN_LEN can't be told apart from ordinary text, so they are not matched.
Every decision fails closed: an internal error denies the tool call.
"""
import json, os, re, shlex, sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import pwmigrate as pm  # noqa: E402  (main-guarded: importing runs nothing)

MIN_LEN = 4
PWMIGRATE = os.path.join(pm.HERE, "pwmigrate.py")
AGENT_SUBCOMMANDS = {"init", "ingest", "filter", "reconcile", "backup", "tagged",
                     "status", "cleanup", "leftovers"}  # not "wizard": that one is the user's
SHELL_META = set(";|&<>()$`\n\\")
REDACTED = "[REDACTED]"


def real(path):
    return os.path.realpath(os.path.expanduser(path or "."))


WORK = real(pm.WORK)
DOWNLOADS = real(pm.DOWNLOADS)
TMP = real(pm.tempfile.gettempdir())


def under(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


# ---------- known secrets ----------

def secret_files():
    files = []
    for d, only_exports in ((WORK, False), (DOWNLOADS, True)):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for f in names:
            fp = os.path.join(d, f)
            if f.lower().endswith(".csv") and os.path.isfile(fp) and (not only_exports or pm.is_password_export(fp)):
                files.append(fp)
    return files


def secrets():
    """{password: {hosts}} for every password long enough to match reliably."""
    out = {}
    for fp in secret_files():
        try:
            for r in pm.read_rows(fp):
                if len(r["pw"]) >= MIN_LEN:
                    out.setdefault(r["pw"], set()).add(pm.host_of(r["url"]) or "?")
        except Exception:
            continue
    return out


def pattern(known):
    if not known:
        return None
    return re.compile("|".join(re.escape(s) for s in sorted(known, key=len, reverse=True)))


# ---------- decisions ----------

def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": f"pwmigrate guard: {reason}"}}))
    sys.exit(0)


def is_age_key(path):
    try:
        with open(path, "rb") as f:
            return b"AGE-SECRET-KEY-" in f.read(4096)
    except OSError:
        return False


def check_path_read(path):
    rp = real(path)
    if under(rp, WORK) and not rp.endswith(".tsv"):
        deny(f"{path} is in the work dir. Only the .tsv reports there may be read; "
             "use `pwmigrate.py status` for the rest.")
    if os.path.isfile(rp) and rp.lower().endswith(".csv") and pm.is_password_export(rp):
        deny(f"{path} is a password export. Move it in with `pwmigrate.py ingest`; never open it.")
    if os.path.isfile(rp) and is_age_key(rp):
        deny(f"{path} holds an age private key")


def check_search_root(path):
    rp = real(path)
    for protected in (WORK, DOWNLOADS):
        if under(protected, rp) or under(rp, protected):
            deny(f"searching {path} would read inside {protected}. Search a narrower folder.")


def check_written_text(text, where):
    pat = pattern(secrets())
    if text and pat and pat.search(text):
        deny(f"the content for {where} contains a saved password")


def sensitive(cmd):
    markers = [WORK, pm.WORK, DOWNLOADS, "Downloads", TMP, "/var/folders", "TMPDIR", "PWMIGRATE",
               "pwmigrate", ".csv", ".age", "AGE-SECRET-KEY", "Passwords"]
    return any(m and m in cmd for m in markers)


def plain_pwmigrate_call(cmd):
    """True for exactly `python3 [-I] [-B] <this skill>/scripts/pwmigrate.py <agent subcommand> [args]`."""
    if any(c in SHELL_META for c in cmd):
        return False
    try:
        argv = shlex.split(cmd)
    except ValueError:
        return False
    if not argv or (argv[0] != "python3" and not argv[0].endswith("/python3")):
        return False
    argv = argv[1:]
    while argv and argv[0] in ("-I", "-B"):
        argv = argv[1:]
    return (len(argv) >= 2 and real(argv[0]) == real(PWMIGRATE)
            and argv[1] in AGENT_SUBCOMMANDS)


def pre(ev):
    tool, ti = ev.get("tool_name", ""), ev.get("tool_input") or {}
    if tool == "Read":
        check_path_read(ti.get("file_path"))
    elif tool == "NotebookRead":
        check_path_read(ti.get("notebook_path"))
    elif tool == "Grep":
        check_search_root(ti.get("path") or ev.get("cwd") or ".")
    elif tool in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
        path = ti.get("file_path") or ti.get("notebook_path")
        if under(real(path), WORK) or (under(real(path), DOWNLOADS) and path.lower().endswith(".csv")):
            deny(f"agents may not write {path}")
        text = " ".join(str(ti.get(k, "")) for k in ("content", "new_string", "new_source"))
        text += " ".join(str(e.get("new_string", "")) for e in ti.get("edits") or [])
        check_written_text(text, path)
    elif tool == "Bash":
        cmd = ti.get("command", "")
        inner = unwrap(cmd)
        if inner is not None:
            # already redacted: still apply every rule to what runs inside
            if sensitive(inner) or re.search(r"\bwizard\b", inner):
                deny("this command touches password files or the work dir; use pwmigrate.py")
            check_written_text(inner, "this command")
            sys.exit(0)
        if re.search(r"\bpwmigrate(\.py)?\b.*\bwizard\b", cmd):
            deny("the wizard is for the user to run in their own terminal. Ask them to run: "
                 f"python3 -I {PWMIGRATE} wizard")
        if sensitive(cmd) and not plain_pwmigrate_call(cmd):
            deny("this command touches password files or the work dir. Only a plain "
                 f"`python3 -I {PWMIGRATE} <{'|'.join(sorted(AGENT_SUBCOMMANDS))}> ...` "
                 "is allowed there: no pipes, redirects, env prefixes or substitutions.")
        check_written_text(cmd, "this command")
        if plain_pwmigrate_call(cmd) or not secret_files():
            sys.exit(0)  # pwmigrate never prints passwords; the post tripwire still checks its output
        # Any other command must pipe its output through `redact`. The hook does not rewrite the
        # input itself (updatedInput): auto mode refuses inputs changed after its review. Instead it
        # denies and names the exact command to run, so the permission check sees what will run.
        deny("password files are present, so other commands must run with their output redacted. "
             f"Run exactly this instead:\n{wrap(cmd)}")
    sys.exit(0)


REDACT_SUFFIX = f"\n}} 2>&1 | python3 -I {shlex.quote(os.path.realpath(__file__))} redact"
REDACT_PREFIX = "set -o pipefail; { "


def wrap(cmd):
    return REDACT_PREFIX + cmd + REDACT_SUFFIX


def unwrap(cmd):
    """The inner command of an exactly-wrapped command, else None."""
    if cmd.startswith(REDACT_PREFIX) and cmd.endswith(REDACT_SUFFIX):
        inner = cmd[len(REDACT_PREFIX):-len(REDACT_SUFFIX)]
        if "\n}" not in inner:  # no closing the brace group early to escape the pipe
            return inner
    return None


def strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from strings(v)


def post(ev):
    known = secrets()
    pat = pattern(known)
    if not pat:
        sys.exit(0)
    hits = set()
    for s in strings(ev.get("tool_response")):
        for m in pat.finditer(s):
            hits |= known.get(m.group(0), set())
    if hits:
        msg = (f"pwmigrate guard: a saved password appeared in {ev.get('tool_name')} output "
               f"(hosts: {', '.join(sorted(hits))}). Session stopped so it goes no further. "
               "Consider changing the passwords for those hosts.")
        print(json.dumps({"continue": False, "stopReason": msg, "decision": "block", "reason": msg}))
    sys.exit(0)


def redact():
    pat = pattern(secrets())
    data = sys.stdin.buffer.read().decode("utf-8", "replace")
    sys.stdout.write(pat.sub(REDACTED, data) if pat else data)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if mode == "redact":
            redact()
        elif mode in ("pre", "post"):
            ev = json.load(sys.stdin)
            (pre if mode == "pre" else post)(ev)
        else:
            sys.exit("usage: guard.py pre|post|redact")
    except SystemExit:
        raise
    except Exception as e:  # fail closed
        print(f"pwmigrate guard error ({type(e).__name__}); blocking to be safe", file=sys.stderr)
        sys.exit(2)
