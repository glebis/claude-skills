#!/usr/bin/env python3
"""Chrome-family -> Apple Passwords migration helper.

Never prints passwords. Every report shows status, reason, host, username only.
All plaintext lives in one owner-only work directory (default: $TMPDIR/chrome-to-apple-passwords).

Recommended: run `wizard` in your own terminal. It walks the whole migration with prompts,
and no agent sees any of it.

Every subcommand re-executes itself under macOS sandbox-exec: no network (except DNS on port 53
for `filter --dns`), no reads in your home folder outside the files it needs, writes only to the
work dir and the paths you name. It refuses to run unsandboxed unless PWMIGRATE_SANDBOX=off.

Subcommands (run in order):
  wizard                     interactive end-to-end run (terminal only, never through an agent)
  init                       create the work dir, check tools
  ingest FILE                move an export into the work dir; detects Chrome vs Apple format
                             (Apple export before import -> apple-before.csv, after import -> apple-after.csv)
  filter [--dns [--resolver system|IP]] [--keep-hosts F] [--drop-hosts F]
                             --dns sends every hostname (never usernames/passwords) to the resolver
                             chrome.csv (+ apple-before.csv) -> import.csv + report.tsv
  reconcile                  import.csv vs apple-after.csv -> unpreserved.csv + reconcile.tsv
  backup --out F.age (--identity KEYFILE | --recipient AGE1...)
                             age-encrypt unpreserved.csv, verify roundtrip when identity given
  tagged                     fallback without age: unpreserved.csv -> tagged.csv with "(chrome)" usernames
  status                     what is in the work dir, counts only
  cleanup                    move every file in the work dir to the Trash
  leftovers --dir D [--trash]
                             list (or trash) other password exports still in folder D
"""
import argparse, csv, ctypes, hashlib, ipaddress, os, re, shutil, stat, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

os.umask(0o077)  # every file this script (or age, dig, trash under it) creates is owner-only
HERE = os.path.dirname(os.path.realpath(__file__))
SKILL_DIR = os.path.dirname(HERE)
WORK = os.environ.get("PWMIGRATE_DIR") or os.path.join(tempfile.gettempdir(), "chrome-to-apple-passwords")
# Only the guard hooks use this, as a folder to protect. It never decides where files go:
# the wizard and the CLI always take locations from the user.
DOWNLOADS = os.path.expanduser(os.environ.get("PWMIGRATE_DOWNLOADS") or "~/Downloads")
APPLE_HEADER = ["Title", "URL", "Username", "Password", "Notes", "OTPAuth"]
CHROME_HEADER = ["name", "url", "username", "password", "note"]
LAN_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")]
LOCAL_SUFFIXES =(".local", ".lan", ".home", ".internal", ".localdomain", ".test", ".arpa")
HOSTNAME_RE = re.compile(r"[a-z0-9_](?:[a-z0-9_.-]{0,251}[a-z0-9])?")
RESOLVER = "1.1.1.1"  # set from --resolver; "system" = the Mac's configured resolver
ROUTER_HOSTS = {
    "router", "gateway", "fritz.box", "myfritz.net", "speedport.ip", "routerlogin.net",
    "routerlogin.com", "router.asus.com", "tplinkwifi.net", "tplinklogin.net", "easy.box",
    "o2.box", "mywifiext.net", "orbilogin.com", "deco.local", "unifi", "pi.hole",
}


# ---------- helpers ----------

def p(name):
    return os.path.join(WORK, name)


def host_of(url):
    url = (url or "").strip()
    if not url:
        return ""
    if url.startswith("android://"):
        return url.split("@")[-1].strip("/").lower()
    if "://" not in url:
        url = "https://" + url
    h = (urlparse(url).hostname or "").lower().rstrip(".")
    return h[4:] if h.startswith("www.") else h


def site(host):
    """Rough registrable domain (last two labels). Good enough for matching, not for security."""
    return ".".join(host.split(".")[-2:])


def key(host, user, pw):
    return hashlib.sha256(f"{host}\0{user}\0{pw}".encode()).hexdigest()


def header_of(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return next(csv.reader(f), [])


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {k.lower(): (v or "") for k, v in r.items() if k}
            yield {
                "name": r.get("name") or r.get("title", ""),
                "url": r.get("url", ""),
                "user": r.get("username", ""),
                "pw": r.get("password", ""),
                "note": r.get("note") or r.get("notes", ""),
                "otp": r.get("otpauth", ""),
            }


def write_private_csv(path, header, rows):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def apple_row(r, host):
    return [r["name"] or host, r["url"], r["user"], r["pw"], r["note"], r["otp"]]


def write_tsv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(header)
        w.writerows(rows)


def is_password_export(path):
    try:
        hdr = [h.strip().lower() for h in header_of(path)]
    except Exception:
        return False
    return hdr[:5] == CHROME_HEADER or hdr[:4] == [h.lower() for h in APPLE_HEADER[:4]]


def ensure_workdir(create=True):
    """Work dir must be a real directory (no symlink), owned by us, mode 700."""
    if create:
        os.makedirs(WORK, mode=0o700, exist_ok=True)
    if not os.path.lexists(WORK):
        return
    st = os.lstat(WORK)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        sys.exit(f"refusing: {WORK} is a symlink or not a directory")
    if st.st_uid != os.getuid():
        sys.exit(f"refusing: {WORK} is not owned by you")
    os.chmod(WORK, 0o700)


def need(path, hint):
    if not os.path.exists(path):
        sys.exit(f"missing {os.path.basename(path)}: {hint}")


def lines(path):
    if not path:
        return set()
    return {l.strip().lower() for l in open(path) if l.strip() and not l.startswith("#")}


def is_lan(host, keep):
    if host in ROUTER_HOSTS or host in keep:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    # RFC 1918 / ULA only. ip.is_private also covers TEST-NET and other reserved ranges.
    return any(ip in n for n in LAN_NETS if n.version == ip.version)


# ---------- DNS ----------

def _dig(host, rtype):
    try:
        server = [] if RESOLVER == "system" else [f"@{RESOLVER}"]
        out = subprocess.run(["dig", "+time=3", "+tries=2", *server, host, rtype],
                             capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return "unknown", False
    m = re.search(r"status: (\w+)", out)
    status = m.group(1) if m else "unknown"
    ans = re.search(r"ANSWER: (\d+)", out)
    return status, bool(ans and int(ans.group(1)) > 0)


def dns_state(host):
    """alive | dead | unknown. Only NXDOMAIN or 'exists but has no address' counts as dead."""
    if not HOSTNAME_RE.fullmatch(host):
        return "unknown"  # never hand dig anything but a plain hostname (no leading '-', no spaces)
    if shutil.which("dig"):
        status, ok = _dig(host, "A")
        if ok:
            return "alive"
        if status == "NXDOMAIN":
            return "dead"
        if status == "NOERROR":
            s2, ok2 = _dig(host, "AAAA")
            return "alive" if ok2 else ("dead" if s2 == "NOERROR" else "unknown")
        return "unknown"
    import socket
    socket.setdefaulttimeout(3)
    for _ in range(3):
        try:
            socket.getaddrinfo(host, 443)
            return "alive"
        except socket.gaierror as e:
            if e.errno == socket.EAI_NONAME:
                return "dead"
    return "unknown"


# ---------- commands ----------

def cmd_init(a):
    ensure_workdir()
    print("workdir:", WORK)
    print("sandbox    ", "on" if in_sandbox() else "OFF")
    for tool in ("dig", "age", "age-keygen", "trash"):
        print(f"{tool:11}", "ok" if shutil.which(tool) else "missing")


def cmd_ingest(a):
    ensure_workdir()
    hdr = [h.strip().lower() for h in header_of(a.file)]
    if hdr[:5] == CHROME_HEADER:
        dest = "chrome.csv"
    elif hdr[:4] == [h.lower() for h in APPLE_HEADER[:4]]:
        dest = "apple-after.csv" if os.path.exists(p("import.csv")) else "apple-before.csv"
    else:
        sys.exit(f"unrecognised CSV header: {hdr}")
    shutil.move(a.file, p(dest))
    os.chmod(p(dest), 0o600)
    print(f"{os.path.basename(a.file)} -> {p(dest)} ({sum(1 for _ in read_rows(p(dest)))} rows)")


def cmd_filter(a):
    need(p("chrome.csv"), "run ingest on the Chrome export")
    keep_extra, manual = lines(a.keep_hosts), lines(a.drop_hosts)
    apple_exact, apple_user = set(), set()
    if os.path.exists(p("apple-before.csv")):
        for r in read_rows(p("apple-before.csv")):
            h = host_of(r["url"])
            apple_exact.add(key(h, r["user"], r["pw"]))
            apple_user.add((h, r["user"]))
    else:
        print("note: no apple-before.csv, so 'already in Apple Passwords' is not checked")

    seen, kept, report = set(), [], []
    for r in read_rows(p("chrome.csv")):
        h = host_of(r["url"])
        k = key(h, r["user"], r["pw"])
        reason = None
        if not r["pw"]:
            reason = "empty-password"
        elif r["url"].startswith("android://"):
            reason = "android-app"
        elif not h:
            reason = "no-host"
        elif is_lan(h, keep_extra):
            reason = None  # router / LAN admin: always keep
        elif h == "localhost" or h.endswith(LOCAL_SUFFIXES):
            reason = "local"
        else:
            try:
                ipaddress.ip_address(h)
                reason = "public-ip"
            except ValueError:
                if "." not in h:
                    reason = "single-label"
        if not reason and (h in manual or any(h.endswith("." + m) for m in manual)):
            reason = "manual-drop"
        if not reason and k in seen:
            reason = "duplicate"
        if not reason and k in apple_exact:
            reason = "already-in-apple"
        seen.add(k)
        if reason:
            report.append(["drop", reason, h, r["user"]])
        else:
            flag = "apple-conflict" if (h, r["user"]) in apple_user else ""
            kept.append((h, r, flag))

    if a.dns:
        keep_extra_all = keep_extra
        hosts = sorted({h for h, _, _ in kept if not is_lan(h, keep_extra_all)})
        global RESOLVER
        RESOLVER = a.resolver
        print(f"dns: sending {len(hosts)} hostnames to resolver '{RESOLVER}' ...", file=sys.stderr)
        with ThreadPoolExecutor(4) as ex:
            state = dict(zip(hosts, ex.map(dns_state, hosts)))
        still = []
        for h, r, flag in kept:
            s = state.get(h, "alive")
            if s == "dead":
                report.append(["drop", "dns-dead", h, r["user"]])
            else:
                still.append((h, r, flag or ("dns-unknown" if s == "unknown" else "")))
        kept = still

    write_private_csv(p("import.csv"), APPLE_HEADER, [apple_row(r, h) for h, r, _ in kept])
    report += [["keep", flag, h, r["user"]] for h, r, flag in kept]
    write_tsv(p("report.tsv"), ["status", "reason", "host", "username"], sorted(report))

    counts = {}
    for s, why, *_ in report:
        label = f"{s}:{why}" if why else s
        counts[label] = counts.get(label, 0) + 1
    print("total  :", len(report))
    for k_, v in sorted(counts.items()):
        print(f"  {k_:28} {v}")
    print("import :", p("import.csv"))
    print("report :", p("report.tsv"))


def cmd_reconcile(a):
    need(p("import.csv"), "run filter first")
    need(p("apple-after.csv"), "export Apple Passwords again after the import and ingest it")
    after = list(read_rows(p("apple-after.csv")))
    exact = {key(host_of(r["url"]), r["user"], r["pw"]) for r in after}
    by_pw = {}
    for r in after:
        by_pw.setdefault(r["pw"], []).append((host_of(r["url"]), r["user"]))
    after_hu = {(host_of(r["url"]), r["user"]) for r in after}

    rows, unpreserved, counts = [], [], {}
    for r in read_rows(p("import.csv")):
        h = host_of(r["url"])
        same_site_pw = [x for x in by_pw.get(r["pw"], []) if site(x[0]) == site(h)]
        if key(h, r["user"], r["pw"]) in exact:
            st = "ok"
        elif not r["user"] and same_site_pw:
            st = "merged"  # Apple folds username-less entries into one with the same password
        else:
            if (h, r["user"]) in after_hu:
                st = "skipped-different-password"
            elif same_site_pw:
                st = "stored-under-other-username"
            else:
                st = "not-found"
            unpreserved.append(apple_row(r, h))
        counts[st] = counts.get(st, 0) + 1
        rows.append([st, h, r["user"]])

    write_private_csv(p("unpreserved.csv"), APPLE_HEADER, unpreserved)
    write_tsv(p("reconcile.tsv"), ["state", "host", "username"], sorted(rows))
    total = sum(counts.values())
    print(f"imported entries: {total}")
    for k_, v in sorted(counts.items()):
        print(f"  {k_:30} {v}")
    print(f"unpreserved -> {p('unpreserved.csv')} ({len(unpreserved)} rows)")
    for st, h, u in sorted(rows):
        if st not in ("ok", "merged"):
            print(f"  {st}\t{h}\t{u or '-'}")
    print("SAFE TO WIPE once unpreserved rows are backed up" if unpreserved else "SAFE TO WIPE: nothing unpreserved")


def cmd_backup(a):
    need(p("unpreserved.csv"), "run reconcile first")
    if not shutil.which("age"):
        sys.exit("age not installed: brew install age, or use the 'tagged' fallback")
    recipient = a.recipient
    if not recipient:
        if not a.identity:
            sys.exit("give --identity KEYFILE or --recipient AGE1...")
        recipient = subprocess.run(["age-keygen", "-y", os.path.expanduser(a.identity)],
                                   capture_output=True, text=True, check=True).stdout.strip()
    out = os.path.expanduser(a.out)
    if os.path.exists(out):
        sys.exit(f"{out} already exists; refusing to overwrite an earlier backup. Choose another --out.")
    subprocess.run(["age", "-r", recipient, "-o", out, p("unpreserved.csv")], check=True)
    os.chmod(out, 0o600)
    n = sum(1 for _ in read_rows(p("unpreserved.csv")))
    if a.identity:
        dec = subprocess.run(["age", "-d", "-i", os.path.expanduser(a.identity), out],
                             capture_output=True, check=True).stdout
        if dec != open(p("unpreserved.csv"), "rb").read():
            sys.exit("ROUNDTRIP FAILED: backup does not decrypt to the same bytes")
        print("roundtrip OK")
    else:
        print("roundtrip NOT checked (recipient only). Decrypt once before wiping Chrome.")
    print(f"backup: {out} ({n} rows)")


def cmd_tagged(a):
    need(p("unpreserved.csv"), "run reconcile first")
    rows = []
    for r in read_rows(p("unpreserved.csv")):
        r["user"] = f"{r['user']} (chrome)" if r["user"] else "(chrome)"
        rows.append(apple_row(r, host_of(r["url"])))
    write_private_csv(p("tagged.csv"), APPLE_HEADER, rows)
    print(f"tagged import file: {p('tagged.csv')} ({len(rows)} rows). Import it, then search '(chrome)'.")


def cmd_status(a):
    if not os.path.isdir(WORK):
        print("no workdir yet:", WORK)
        return
    print("workdir:", WORK)
    for f in sorted(os.listdir(WORK)):
        fp = p(f)
        n = sum(1 for _ in read_rows(fp)) if f.endswith(".csv") else "-"
        print(f"  {f:18} rows={n}")


def cmd_cleanup(a):
    if not os.path.isdir(WORK):
        print("nothing to clean")
        return
    files = [p(f) for f in os.listdir(WORK)]
    if shutil.which("trash"):
        subprocess.run(["trash", *files, WORK], check=True)
    else:
        for f in files + [WORK]:
            # path passed as argv, never interpolated into the AppleScript source
            subprocess.run(["osascript", "-e", "on run argv",
                            "-e", 'tell application "Finder" to delete (POSIX file (item 1 of argv))',
                            "-e", "end run", f],
                           check=True, capture_output=True)
    print(f"moved {len(files)} files to the Trash. They stay readable until the Trash is emptied.")


def cmd_leftovers(a):
    d = os.path.expanduser(a.dir)
    found = []
    for f in sorted(os.listdir(d)):
        fp = os.path.join(d, f)
        if f.lower().endswith(".csv") and os.path.isfile(fp) and is_password_export(fp):
            found.append(fp)
    if not found:
        print(f"no password exports left in {d}")
        return
    for fp in found:
        print("password export:", os.path.basename(fp))
    if a.trash:
        if shutil.which("trash"):
            subprocess.run(["trash", *found], check=True)
        else:
            for fp in found:
                subprocess.run(["osascript", "-e", "on run argv",
                                "-e", 'tell application "Finder" to delete (POSIX file (item 1 of argv))',
                                "-e", "end run", fp], check=True, capture_output=True)
        print(f"moved {len(found)} files to the Trash")


# ---------- sandbox ----------

def in_sandbox():
    try:
        return ctypes.CDLL(None).sandbox_check(os.getpid(), None, 0) == 1
    except Exception:
        return False


def _q(path):
    path = os.path.realpath(os.path.expanduser(path))
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def sandbox_profile(a):
    """SBPL profile for one subcommand. Later rules override earlier ones."""
    home = os.path.expanduser("~")
    tmp = tempfile.gettempdir()
    read_write = {WORK, tmp}
    read_only = {SKILL_DIR, sys.base_prefix, sys.prefix}
    execs = {"/usr/bin", "/bin", "/usr/sbin", "/Library/Developer", sys.base_prefix}
    for tool in ("age", "age-keygen"):
        if shutil.which(tool):
            execs.add(os.path.dirname(os.path.realpath(shutil.which(tool))))
    if a.cmd == "ingest":
        read_write.add(os.path.dirname(os.path.abspath(a.file)))
    if a.cmd == "filter":
        read_only |= {f for f in (a.keep_hosts, a.drop_hosts) if f}
    if a.cmd == "backup":
        read_write.add(os.path.dirname(os.path.abspath(os.path.expanduser(a.out))))
        if a.identity:
            read_only.add(a.identity)
    if a.cmd == "leftovers":
        (read_write if a.trash else read_only).add(a.dir)
    if a.cmd in ("cleanup", "leftovers"):
        read_write.add(os.path.join(home, ".Trash"))

    rules = [
        "(version 1)", "(allow default)",
        f"(deny file-read* (subpath {_q(home)}))",
        "(deny file-write* (subpath \"/\"))",
        '(allow file-write* (subpath "/dev"))',
        "(deny process-exec*)",
        "(deny network*)",
    ]
    rules += [f"(allow file-read* (subpath {_q(x)}))" for x in read_only | read_write]
    rules += [f"(allow file-write* (subpath {_q(x)}))" for x in read_write]
    rules += [f"(allow process-exec* (subpath {_q(x)}))" for x in execs]
    if a.cmd == "filter" and a.dns:
        # DNS only: queries go out to port 53; dig also needs a local socket to hear the reply
        rules += ['(allow network-outbound (remote udp "*:53") (remote tcp "*:53"))',
                  '(allow network-bind (local udp "*:*") (local tcp "*:*"))',
                  '(allow network-inbound (local udp "*:*"))',
                  '(allow network-outbound (literal "/private/var/run/mDNSResponder"))']
    return "\n".join(rules)


def enter_sandbox(a, argv):
    if a.cmd == "wizard" or in_sandbox():
        return  # the wizard runs every data step as a sandboxed child
    if os.environ.get("PWMIGRATE_SANDBOX") == "off":
        print("WARNING: PWMIGRATE_SANDBOX=off, running without the sandbox", file=sys.stderr)
        return
    sb = shutil.which("sandbox-exec")
    if not sb:
        sys.exit("sandbox-exec not found. Set PWMIGRATE_SANDBOX=off to run without the sandbox.")
    os.execv(sb, [sb, "-p", sandbox_profile(a), sys.executable, "-I", "-B",
                  os.path.realpath(__file__), *argv])


# ---------- wizard (non-agentic, deterministic) ----------

BROWSERS = {
    "1": ("Chrome / Chrome Beta", "chrome://password-manager/settings → Export passwords"),
    "2": ("Arc", "Settings → Passwords → Export"),
    "3": ("Brave", "brave://password-manager/settings → Export passwords"),
    "4": ("Edge", "edge://wallet/passwords → Settings → Export passwords"),
    "5": ("Vivaldi", "vivaldi://password-manager/settings → Export passwords"),
}


def export_kind(path):
    try:
        hdr = [h.strip().lower() for h in header_of(path)]
    except Exception:
        return None
    if hdr[:5] == CHROME_HEADER:
        return "chrome"
    if hdr[:4] == [h.lower() for h in APPLE_HEADER[:4]]:
        return "apple"
    return None


def ask(prompt, choices=None, default=None):
    while True:
        s = input(prompt).strip()
        if not s and default is not None:
            return default
        if choices is None or s.lower() in choices:
            return s.lower() if choices else s
        print(f"  answer one of: {', '.join(choices)}")


def ask_path(prompt, kind):
    """A location the user types. No default: the skill never picks folders for the user.
    kind 'dir' must be an existing folder; kind 'file' needs an existing parent folder."""
    while True:
        s = input(prompt).strip()
        if not s:
            continue
        path = os.path.abspath(os.path.expanduser(s))
        if kind == "dir" and os.path.isdir(path):
            return path
        if kind == "file" and os.path.isdir(os.path.dirname(path)) and not os.path.isdir(path):
            return path
        print(f"  {'no such folder' if kind == 'dir' else 'its folder does not exist'}: {path}")


def run_step(*argv):
    print(f"\n$ pwmigrate {' '.join(argv)}")
    r = subprocess.run([sys.executable, "-I", "-B", os.path.realpath(__file__), *argv])
    if r.returncode:
        sys.exit(f"\nstep '{argv[0]}' failed (exit {r.returncode}). Fix it and rerun the wizard; "
                 f"files already in {WORK} are reused.")


def wait_for_export(folder, kind, label, since):
    """Find the export the user just saved to `folder`, by header, never by reading rows."""
    while True:
        input(f"  Press Enter once the {label} export is in {folder}… ")
        found = sorted(((os.path.getmtime(fp), fp) for fp in
                        (os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(".csv"))
                        if os.path.isfile(fp) and export_kind(fp) == kind), reverse=True)
        fresh = [fp for t, fp in found if t >= since]
        if fresh:
            print(f"  found: {os.path.basename(fresh[0])}")
            return fresh[0]
        if found:
            t, fp = found[0]
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(t))
            if ask(f"  No new export. Use older '{os.path.basename(fp)}' from {when}? [y/N] ", ("y", "n"), "n") == "y":
                return fp
        else:
            print(f"  no {label} export in {folder} yet")


def tsv_rows(name):
    with open(p(name), newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def step(n, title):
    print(f"\n━━ {n}/8 {title} " + "━" * max(0, 50 - len(title)))


def cmd_wizard(a):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit("wizard is interactive: run it yourself in a terminal, not through an agent or a pipe")
    print("Chrome → Apple Passwords. Passwords are never shown; every data step runs sandboxed.")
    print("Ctrl-C stops at any point; rerunning reuses what is already done.")

    step(1, "Preflight")
    run_step("init")
    if not shutil.which("age"):
        print("  age is not installed: unpreserved entries can only be re-imported with a '(chrome)' tag.")
        print("  For an encrypted backup instead: brew install age, then rerun.")
    print("\n  Which folder will you save the password exports to? It is checked for")
    print("  exports in steps 2 and 5, and for forgotten ones in step 8.")
    exports = ask_path("  Exports folder: ", "dir")

    step(2, "Export both sides")
    if os.path.exists(p("apple-before.csv")) and os.path.exists(p("chrome.csv")):
        print("  both exports already ingested, skipping")
    else:
        print(f"  a) Passwords app → File → Export All Passwords… → save to {exports}")
        since = time.time()
        if ask("     Skip the Apple export? (then entries Apple already has are not filtered) [y/N] ",
               ("y", "n"), "n") == "n":
            run_step("ingest", wait_for_export(exports, "apple", "Apple Passwords", since))
        b = ask("  b) Browser: " + ", ".join(f"[{k}] {v[0]}" for k, v in BROWSERS.items()) + " ",
                tuple(BROWSERS), "1")
        print(f"     {BROWSERS[b][1]} → save to {exports}")
        since = time.time()
        run_step("ingest", wait_for_export(exports, "chrome", BROWSERS[b][0], since))

    step(3, "Filter")
    print("  Checking for dead sites sends every saved hostname (no usernames or passwords)")
    print("  to a DNS resolver, which reveals which sites you have accounts on.")
    d = ask("  [1] Cloudflare 1.1.1.1  [2] this Mac's resolver  [3] no DNS check  (default 1) ",
            ("1", "2", "3"), "1")
    dns = {"1": ["--dns"], "2": ["--dns", "--resolver", "system"], "3": []}[d]
    keep_file = p("keep-hosts.txt")
    extra = ["--keep-hosts", keep_file] if os.path.exists(keep_file) else []
    run_step("filter", *dns, *extra)
    unusual = [r for r in tsv_rows("report.tsv")
               if r["reason"] in ("single-label", "public-ip", "dns-dead", "local")]
    if unusual:
        print("\n  Dropped, but maybe still in use (e.g. a NAS or an old server):")
        for r in unusual:
            print(f"    {r['reason']:13} {r['host']:40} {r['username'] or '-'}")
        keep = ask("  Hosts to keep anyway, space-separated (Enter for none): ", default="")
        if keep:
            with open(keep_file, "a") as f:
                f.write("\n".join(keep.lower().split()) + "\n")
            run_step("filter", *dns, "--keep-hosts", keep_file)

    step(4, "Import into Apple Passwords")
    print("  Passwords app → File → Import Passwords… → press ⌘⇧G and paste:")
    print(f"    {p('import.csv')}")
    if shutil.which("pbcopy"):
        subprocess.run(["pbcopy"], input=p("import.csv").encode())
        print("  (path copied to the clipboard)")
    print("  Ignore Apple's list of skipped items: step 5 checks every entry.")
    since = time.time()
    input("  Press Enter after the import finishes… ")

    step(5, "Check what arrived")
    print(f"  Passwords app → File → Export All Passwords… → save to {exports} again")
    run_step("ingest", wait_for_export(exports, "apple", "Apple Passwords (after import)", since))
    run_step("reconcile")
    lost = sum(1 for _ in read_rows(p("unpreserved.csv")))

    step(6, "Keep what Apple skipped")
    if not lost:
        print("  nothing to keep: every imported entry is in Apple Passwords")
    else:
        print(f"  {lost} entries are not in Apple Passwords in their browser version.")
        opts = ("1", "2", "3") if shutil.which("age") else ("2", "3")
        c = ask("  [1] encrypted age backup  [2] re-import tagged '(chrome)'  [3] drop them  "
                f"(default {opts[0]}) ", opts, opts[0])
        if c == "1":
            key = ask_path("  age key file (an existing key, or where to create a new one): ", "file")
            if not os.path.exists(key):
                if ask(f"  {key} does not exist. Create a new key there? [Y/n] ", ("y", "n"), "y") != "y":
                    sys.exit("no key; rerun the wizard when you have one")
                subprocess.run(["age-keygen", "-o", key], check=True, capture_output=True)
                print(f"  new key: {key}  (keep a copy somewhere safe: without it the backup is unreadable)")
            folder = ask_path("  Folder for the encrypted backup: ", "dir")
            base = os.path.join(folder, f"chrome-unpreserved-{time.strftime('%Y%m%d')}")
            out, n = f"{base}.csv.age", 2
            while os.path.exists(out):  # never overwrite an earlier backup
                out, n = f"{base}-{n}.csv.age", n + 1
            run_step("backup", "--out", out, "--identity", key)
            print(f"  decrypt later with: age -d -i {key} {out}")
        elif c == "2":
            run_step("tagged")
            print(f"  Import {p('tagged.csv')} the same way as in step 4, then search '(chrome)'")
            print("  in Passwords, test each login and delete the version that doesn't work.")
            input("  Press Enter when the tagged import is done… ")
        elif ask(f"  Type DROP to confirm the Apple versions of these {lost} are the current ones: ") != "DROP":
            sys.exit("not confirmed; rerun the wizard to choose again")

    step(7, "Wipe the browser")
    print("  Only now is it safe. With browser sync on, deleting Google Password Manager data")
    print("  also clears it from the Google account on other devices (Android etc.).")
    print("  Browser password settings → Delete all data.")
    ask("  Press Enter when done (or after deciding to keep them): ", default="")

    step(8, "Clean up")
    if ask(f"  Move the work dir ({WORK}) to the Trash? [Y/n] ", ("y", "n"), "y") == "y":
        run_step("cleanup")
    run_step("leftovers", "--dir", exports)
    left = [f for f in os.listdir(exports) if f.lower().endswith(".csv")
            and export_kind(os.path.join(exports, f))]
    if left and ask("  Move these exports to the Trash too? [Y/n] ", ("y", "n"), "y") == "y":
        run_step("leftovers", "--dir", exports, "--trash")
    print("\nDone. Empty the Trash yourself: files there are still readable.")
    print("Passwords app → Security lists compromised and reused passwords worth changing.")


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("wizard").set_defaults(fn=cmd_wizard)
    sp.add_parser("init").set_defaults(fn=cmd_init)
    g = sp.add_parser("ingest"); g.add_argument("file"); g.set_defaults(fn=cmd_ingest)
    g = sp.add_parser("filter"); g.add_argument("--dns", action="store_true")
    g.add_argument("--resolver", default="1.1.1.1", help='DNS server IP, or "system"')
    g.add_argument("--keep-hosts"); g.add_argument("--drop-hosts"); g.set_defaults(fn=cmd_filter)
    sp.add_parser("reconcile").set_defaults(fn=cmd_reconcile)
    g = sp.add_parser("backup"); g.add_argument("--out", required=True)
    g.add_argument("--identity"); g.add_argument("--recipient"); g.set_defaults(fn=cmd_backup)
    sp.add_parser("tagged").set_defaults(fn=cmd_tagged)
    sp.add_parser("status").set_defaults(fn=cmd_status)
    sp.add_parser("cleanup").set_defaults(fn=cmd_cleanup)
    g = sp.add_parser("leftovers"); g.add_argument("--trash", action="store_true")
    g.add_argument("--dir", required=True); g.set_defaults(fn=cmd_leftovers)
    return ap


if __name__ == "__main__":
    argv = sys.argv[1:]
    args = build_parser().parse_args(argv)
    enter_sandbox(args, argv)
    ensure_workdir(create=False)
    try:
        args.fn(args)
    except KeyboardInterrupt:
        sys.exit("\nstopped. Rerun to continue; files in the work dir are kept.")
