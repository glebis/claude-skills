#!/usr/bin/env bash
# Synthetic end-to-end test. Offline (no --dns), no real passwords, cleans up after itself.
# Simulates Apple's import: skips rows whose host+username already exist, and merges
# username-less rows whose password already exists.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PW="$HERE/pwmigrate.py"
T="$(mktemp -d)"
export PWMIGRATE_DIR="$T/work"
cleanup_tmp() { if command -v trash >/dev/null; then trash "$T"; else rm -rf "$T"; fi; }  # synthetic data only
trap cleanup_tmp EXIT
fail() { echo "FAIL: $*"; exit 1; }

mkdir -p "$T/dl"
cat > "$T/dl/Chrome Passwords.csv" <<'EOF'
name,url,username,password,note
ex,https://example.com/login,alice,p1,
ex,https://www.example.com/,alice,p1,
ex2,https://example.com/,alice,p2,
gh,https://github.com,alice,new,
nouser,https://wikipedia.org,,w1,
fritz,http://fritz.box/,admin,r1,
lan,http://192.168.1.1/,admin,r2,
nas,http://nas/,admin,r3,
vps,http://203.0.113.5/,root,x,
dev,http://localhost:3000/,a,b,
app,android://h@com.foo/,u,x,
empty,https://example.org,u,,
EOF
printf 'Title,URL,Username,Password,Notes,OTPAuth\ngh,https://github.com,alice,old,,\nwp,https://wikipedia.org,alice,w1,,\n' > "$T/dl/Passwords.csv"

python3 -I "$PW" ingest "$T/dl/Chrome Passwords.csv" >/dev/null
python3 -I "$PW" ingest "$T/dl/Passwords.csv" >/dev/null
python3 -I "$PW" filter >/dev/null
R="$PWMIGRATE_DIR/report.tsv"
grep -q $'^keep\t\t192.168.1.1\tadmin' "$R" || fail "LAN IP not kept"
grep -q $'^keep\t\tfritz.box\tadmin' "$R"   || fail "router host not kept"
grep -q $'^drop\tpublic-ip\t203.0.113.5' "$R" || fail "public IP not dropped"
grep -q $'^drop\tsingle-label\tnas' "$R"     || fail "single-label not dropped"
grep -q $'^drop\tduplicate\texample.com' "$R" || fail "duplicate not dropped"
grep -q $'^keep\tapple-conflict\tgithub.com' "$R" || fail "conflict not flagged"

python3 -I - "$PWMIGRATE_DIR" "$T/dl/Passwords.csv" <<'EOF'
import csv, sys
from urllib.parse import urlparse
W, out_path = sys.argv[1], sys.argv[2]
h = lambda u: (urlparse(u if "://" in u else "https://" + u).hostname or "").removeprefix("www.")
out = list(csv.reader(open(W + "/apple-before.csv")))
have = {(h(r[1]), r[2]) for r in out[1:]}
for r in list(csv.reader(open(W + "/import.csv")))[1:]:
    if (h(r[1]), r[2]) in have:
        continue
    if not r[2] and any(x[3] == r[3] for x in out[1:]):
        continue
    have.add((h(r[1]), r[2])); out.append(r)
csv.writer(open(out_path, "w", newline="")).writerows(out)
EOF
python3 -I "$PW" ingest "$T/dl/Passwords.csv" >/dev/null
OUT="$(python3 -I "$PW" reconcile)"
echo "$OUT" | grep -qE 'merged +1$'                      || fail "merged count"
echo "$OUT" | grep -qE 'skipped-different-password +2$'  || fail "skipped count"
echo "$OUT" | grep -q 'SAFE TO WIPE once'                || fail "safety line"

if command -v age >/dev/null; then
  age-keygen -o "$T/key.txt" 2>/dev/null
  python3 -I "$PW" backup --out "$T/b.age" --identity "$T/key.txt" | grep -q 'roundtrip OK' || fail "backup roundtrip"
  python3 -I "$PW" backup --out "$T/b.age" --identity "$T/key.txt" 2>/dev/null && fail "backup overwrote an existing file"
fi
python3 -I "$PW" tagged | grep -q '2 rows' || fail "tagged"

printf 'name,url,username,password,note\n' > "$T/dl/Chrome Passwords 2.csv"
python3 -I "$PW" leftovers --dir "$T/dl" | grep -q 'Chrome Passwords 2.csv' || fail "leftovers"

# ---------- sandbox ----------
python3 -I "$PW" init | grep -q 'sandbox     on' || fail "sandbox not active"
[ "$(stat -f %Lp "$PWMIGRATE_DIR/report.tsv")" = 600 ] || fail "report.tsv not owner-only"

# ---------- guard hooks ----------
export PWMIGRATE_DOWNLOADS="$T/dl"
G="$HERE/guard.py"
SECRET="hunter2-synthetic"
printf 'Title,URL,Username,Password,Notes,OTPAuth\nx,https://leak.example,bob,%s,,\n' "$SECRET" > "$PWMIGRATE_DIR/extra.csv"
ev() { python3 -I -c 'import json,sys; print(json.dumps({"tool_name": sys.argv[1], "tool_input": json.loads(sys.argv[2]), "cwd": "/"}))' "$1" "$2"; }
pre() { ev "$1" "$2" | python3 -I "$G" pre; }
denied()  { pre "$1" "$2" | grep -q '"deny"' || fail "not denied: $1 $2"; }
allowed() { ! pre "$1" "$2" | grep -q '"deny"' || fail "denied: $1 $2"; }
js() { python3 -I -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$1"; }

denied  Read "{\"file_path\": $(js "$PWMIGRATE_DIR/import.csv")}"
allowed Read "{\"file_path\": $(js "$PWMIGRATE_DIR/report.tsv")}"
denied  Read "{\"file_path\": $(js "$T/dl/Chrome Passwords 2.csv")}"
if [ -f "$T/key.txt" ]; then denied Read "{\"file_path\": $(js "$T/key.txt")}"; fi
denied  Grep "{\"pattern\": \"x\", \"path\": $(js "$T")}"
denied  Write "{\"file_path\": \"/tmp/notes.md\", \"content\": \"pw is $SECRET\"}"
denied  Bash "{\"command\": $(js "cat $PWMIGRATE_DIR/import.csv")}"
denied  Bash "{\"command\": $(js "python3 -I $PW status | cat")}"
denied  Bash "{\"command\": $(js "PWMIGRATE_SANDBOX=off python3 -I $PW filter")}"
denied  Bash "{\"command\": $(js "python3 -I $PW wizard")}"
denied  Bash "{\"command\": $(js "echo $SECRET")}"
allowed Bash "{\"command\": $(js "python3 -I $PW status")}"

# any other command is denied with the exact redacted form to run; that form is then allowed
reissue() { pre Bash "{\"command\": $(js "$1")}" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["hookSpecificOutput"]["permissionDecisionReason"].split("instead:\n",1)[1])'; }
WRAPPED="$(reissue "printf 'hunter2-%s\n' synthetic")"
allowed Bash "{\"command\": $(js "$WRAPPED")}"
OUT="$(bash -c "$WRAPPED")"
[ "$OUT" = "[REDACTED]" ] || fail "redaction: got '$OUT'"
bash -c "$(reissue false)" && fail "exit code lost by wrapper"
denied Bash "{\"command\": $(js "${WRAPPED/printf/cat $PWMIGRATE_DIR/import.csv; printf}")}"
ESCAPE="$(reissue "true")"; ESCAPE="${ESCAPE/true/true
\} ; echo $SECRET ; \{ true}"
denied Bash "{\"command\": $(js "$ESCAPE")}"

# tripwire: stop the session, name the host, never echo the value
POST="$(python3 -I -c 'import json,sys; print(json.dumps({"tool_name":"mcp__x__y","tool_response":{"content":[{"text":"a "+sys.argv[1]+" b"}]}}))' "$SECRET" | python3 -I "$G" post)"
echo "$POST" | grep -q '"continue": false' || fail "tripwire did not stop"
echo "$POST" | grep -q 'leak.example'     || fail "tripwire host"
echo "$POST" | grep -q "$SECRET"          && fail "tripwire echoed the password"
[ -z "$(echo '{"tool_name":"Bash","tool_response":{"stdout":"fine"}}' | python3 -I "$G" post)" ] || fail "tripwire false positive"

echo "selftest OK"
