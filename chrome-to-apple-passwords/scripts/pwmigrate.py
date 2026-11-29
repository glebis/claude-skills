#!/usr/bin/env python3
"""Chrome-family -> Apple Passwords migration helper.

Never prints passwords. Every report shows status, reason, host, username only.
All plaintext lives in one owner-only work directory (default: $TMPDIR/chrome-to-apple-passwords).

Subcommands (run in order):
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
  leftovers [--trash]        list (or trash) other password exports still in ~/Downloads
"""
import argparse, csv, hashlib, ipaddress, os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

WORK = os.environ.get("PWMIGRATE_DIR") or os.path.join(tempfile.gettempdir(), "chrome-to-apple-passwords")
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
    os.makedirs(WORK, exist_ok=True)
    os.chmod(WORK, 0o700)
    print("workdir:", WORK)
    for tool in ("dig", "age", "age-keygen", "trash"):
        print(f"{tool:11}", "ok" if shutil.which(tool) else "missing")


def cmd_ingest(a):
    os.makedirs(WORK, exist_ok=True)
    os.chmod(WORK, 0o700)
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
        if not f.lower().endswith(".csv") or not os.path.isfile(fp):
            continue
        try:
            hdr = [h.strip().lower() for h in header_of(fp)]
        except Exception:
            continue
        if hdr[:5] == CHROME_HEADER or hdr[:4] == [h.lower() for h in APPLE_HEADER[:4]]:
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


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sp = ap.add_subparsers(dest="cmd", required=True)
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
g.add_argument("--dir", default="~/Downloads"); g.set_defaults(fn=cmd_leftovers)
args = ap.parse_args()
args.fn(args)
