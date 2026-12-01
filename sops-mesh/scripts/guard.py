#!/usr/bin/env python3
"""Claude Code hooks for sops-mesh. Deterministic: no model in the loop. Standard library only.

  guard.py pre    PreToolUse. Denies the ways an agent could reach a private key or plaintext:
                  sops decrypt/exec-env/exec-file/edit, age -d, keychain/secret-service lookups,
                  `sopsmesh key|edit|keygen --export|run --raw`, setting SOPS_AGE_* by hand, and
                  Read/Grep/Edit/Write on key files, the sopsmesh config dir and plaintext .env-like
                  files. Writes containing an age private key or a known secret are denied too.
  guard.py post   PostToolUse tripwire. If a tool result contains an age private key or a value whose
                  salted hash `sopsmesh run` recorded, the session is stopped and the variable names
                  (never the values) are reported.

Command checks run on the whole command text, so they also catch `bash -c "…"`, `cd x && …` and
quoting tricks that glob permission rules miss. Any internal error denies the tool call.
"""
import hashlib
import json
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import sopsmesh as sm  # noqa: E402  (main-guarded: importing runs nothing)

MAX_SCAN = 400_000   # characters of tool output checked by the tripwire

BASH_RULES = [   # (regex on the command text, why it is denied)
    (r"\bsops(\.exe)?\b[^\n|;&]*?(\s|^)(decrypt|d|exec-env|exec-file|edit|-d|--decrypt)(\s|$|=)",
     "sops would print or expose decrypted values. Use `sopsmesh run -- <cmd>`."),
    (r"\bage(\.exe)?\b[^\n|;&]*?\s(-d|--decrypt)\b", "age decryption prints plaintext"),
    (r"\bsecurity\s+(find-generic-password|find-internet-password|dump-keychain|export)\b",
     "that reads the macOS keychain"),
    (r"\bsecret-tool\s+(lookup|search)\b", "that reads the Linux secret service"),
    (r"\b(Get-StoredCredential|CredRead|vaultcmd)\b", "that reads Windows Credential Manager"),
    (r"sopsmesh(\.py)?[\"']?\s+key\b", "`sopsmesh key` is for sops only"),
    (r"sopsmesh(\.py)?[\"']?\s+edit\b", "`sopsmesh edit` is for the user's own terminal"),
    (r"sopsmesh(\.py)?[\"']?\s+keygen\b[^\n]*--export", "`keygen --export` prints a private key: user's terminal only"),
    (r"sopsmesh(\.py)?[\"']?\s+run\b[^\n]*--raw", "`run --raw` turns redaction off"),
    (r"\bSOPS_AGE_(KEY|KEY_FILE|KEY_CMD|RECIPIENT)\s*=", "setting SOPS_AGE_* by hand reaches the key"),
    (r"AGE-SECRET-KEY-1", "the command contains an age private key"),
    (r"(age\.key|se-identity|keys\.txt|leakguard\.json)\b", "that touches a key or the leak-guard file"),
]


def real(p):
    return os.path.realpath(os.path.expanduser(p or "."))


CONFIG = real(str(sm.config_dir()))
SOPS_AGE_DIRS = [real("~/.config/sops/age"), real("~/Library/Application Support/sops/age")]
PROTECTED_DIRS = [CONFIG, *SOPS_AGE_DIRS]


def under(path, root):
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": f"sops-mesh guard: {reason}"}}))
    sys.exit(0)


# ---------- known secrets (salted hashes written by `sopsmesh run`) ----------

def find_known(text):
    """Names of recorded secrets that appear in text. One salted hash of the 8 bytes at each position;
    the full-length hash is only computed where that prefix matches. Short (4-7 byte) values, which
    are rare, get their own sliding window."""
    data = sm.load_json(sm.leakguard_path(), {})
    if not data.get("salt"):
        return set()
    salt, full, prefix = bytes.fromhex(data["salt"]), data.get("full", {}), data.get("prefix", {})
    b = text[:MAX_SCAN].encode("utf-8", "replace")
    k = sm.LEAKGUARD_MIN
    h = lambda x: hashlib.sha256(salt + x).hexdigest()  # noqa: E731
    hits = set()
    for i in range(0, len(b) - k + 1):
        for n in prefix.get(h(b[i:i + k]), ()):
            name = full.get(str(n), {}).get(h(b[i:i + n]))
            if name:
                hits.add(name)
    for length, table in full.items():
        n = int(length)
        if n < k:
            for i in range(0, len(b) - n + 1):
                name = table.get(h(b[i:i + n]))
                if name:
                    hits.add(name)
    return hits


def contains_secret(text):
    names = find_known(text)
    if re.search(r"AGE-SECRET-KEY-1[0-9A-Z]{20,}", text):
        names.add("an age private key")
    return names


# ---------- file checks ----------

def is_key_material(path):
    name = os.path.basename(path).lower()
    if name.endswith(".key") or name == "keys.txt" or "identity" in name and name.endswith(".txt"):
        return True
    try:
        with open(path, "rb") as f:
            return b"AGE-SECRET-KEY-1" in f.read(8192)
    except OSError:
        return False


def is_plaintext_env(path):
    name = os.path.basename(path)
    if not sm.ENV_FILE_RE.match(name) or any(x in name for x in (".example", ".sample", ".template")):
        return False
    return os.path.isfile(path) and not sm.is_sops_encrypted(sm.Path(path))


def check_read(path):
    rp = real(path)
    if any(under(rp, d) for d in PROTECTED_DIRS):
        deny(f"{path} is in a key/config folder")
    if is_key_material(rp):
        deny(f"{path} holds key material")
    if is_plaintext_env(rp):
        deny(f"{path} looks like a plaintext secrets file. Encrypt it with `sopsmesh encrypt`, "
             "or check names with `sopsmesh scan` (it never shows values).")


def check_search_root(path):
    rp = real(path)
    for d in PROTECTED_DIRS:
        if under(d, rp) or under(rp, d):
            deny(f"searching {path} would read inside {d}")


# ---------- events ----------

def pre(ev):
    tool, ti = ev.get("tool_name", ""), ev.get("tool_input") or {}
    if tool == "Bash":
        cmd = ti.get("command", "")
        for rx, why in BASH_RULES:
            if re.search(rx, cmd):
                deny(why)
        if contains_secret(cmd):
            deny("the command contains a secret value")
    elif tool in ("Read", "NotebookRead"):
        check_read(ti.get("file_path") or ti.get("notebook_path"))
    elif tool == "Grep":
        check_search_root(ti.get("path") or ev.get("cwd") or ".")
    elif tool in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
        path = ti.get("file_path") or ti.get("notebook_path") or ""
        if any(under(real(path), d) for d in PROTECTED_DIRS):
            deny(f"agents may not write in {os.path.dirname(path)}")
        text = " ".join(str(ti.get(k, "")) for k in ("content", "new_string", "new_source"))
        text += " ".join(str(e.get("new_string", "")) for e in ti.get("edits") or [])
        if contains_secret(text):
            deny(f"the content for {path} contains a secret value")
    sys.exit(0)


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
    names = set()
    for s in strings(ev.get("tool_response")):
        names |= contains_secret(s)
    if names:
        msg = (f"sops-mesh guard: {', '.join(sorted(names))} appeared in {ev.get('tool_name')} output. "
               "Session stopped so it goes no further. Rotate those secrets: treat them as exposed.")
        print(json.dumps({"continue": False, "stopReason": msg, "decision": "block", "reason": msg}))
    sys.exit(0)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if mode not in ("pre", "post"):
            sys.exit("usage: guard.py pre|post")
        (pre if mode == "pre" else post)(json.load(sys.stdin))
    except SystemExit:
        raise
    except Exception as e:  # fail closed
        print(f"sops-mesh guard error ({type(e).__name__}); blocking to be safe", file=sys.stderr)
        sys.exit(2)
