---
name: chrome-to-apple-passwords
description: This skill should be used when migrating saved passwords from Chrome or another Chromium browser (Chrome Beta, Arc, Brave, Edge, Vivaldi) into Apple Passwords / iCloud Keychain on macOS. It filters out junk and dead sites before import, keeps router and LAN logins, checks after import that every entry actually arrived, backs up whatever Apple skipped into an age-encrypted file, and only then lets the browser's passwords be wiped. Never prints passwords. Triggers on "move my Chrome passwords to Keychain", "import passwords into Apple Passwords", "clean up Chrome passwords", "migrate from Chrome password manager", "delete passwords from Chrome after importing".
---

# Chrome → Apple Passwords

Move a Chromium browser's passwords into Apple Passwords with filtering, a check after import, and a backup of anything Apple skipped, so nothing is lost when the browser is wiped.

## Hard rules

- **Never read, print, grep or `cat` a CSV that contains passwords.** Use only `scripts/pwmigrate.py`, whose output shows host and username only. Do not open exports with Read. The `.tsv` reports (`report.tsv`, `reconcile.tsv`) hold only status, host and username, so read them freely.
- All plaintext stays in the script's work directory (`$TMPDIR/chrome-to-apple-passwords`, mode 700; override with `PWMIGRATE_DIR`). Move exports into it with `ingest` immediately; never copy them anywhere else.
- Never wipe the browser before `reconcile` says SAFE TO WIPE **and** every unpreserved row is backed up.
- Exports, imports and the browser wipe need the user's OS password, so the user does them. Give exact menu paths; do not automate them.
- Remind the user that Trash does not destroy files: they must empty the Trash themselves.

## Asking the user

Before each decision point, check whether cenno is available (an `mcp__cenno__ask_user` tool, or `command -v cenno`). If it is, ask through cenno, one question at a time. Otherwise use AskUserQuestion. Keep each question self-contained: name the counts and examples it is about.

## Workflow

Run the script as `python3 -I scripts/pwmigrate.py <cmd>` (path relative to this skill).

### 1. Preflight
`init`. It creates the work dir and reports `dig`, `age`, `trash`. If `age` is missing, offer `brew install age` or plan for the `tagged` fallback in step 6. Ask which browser is in use; only the export page URL differs (see `references/apple-import-quirks.md`).

### 2. Export both sides (user)
1. Apple Passwords → File → Export All Passwords → Downloads.
2. Browser → `chrome://password-manager/settings` (or the browser's equivalent) → Export passwords → Downloads.

`ingest <file>` each one. The format is detected from the header; the first Apple export becomes `apple-before.csv`. Exporting Apple Passwords first is what lets the filter drop entries Apple already has.

### 3. Filter
**Privacy check first:** `--dns` sends every saved hostname (no usernames, no passwords) to a DNS resolver, which reveals which sites the user has accounts on. Ask before using it, offering three choices: Cloudflare `1.1.1.1` (default, most reliable), `--resolver system` (the Mac's own resolver, usually the ISP's or the router's), or no DNS check at all (run `filter` without `--dns`; dead sites then get imported, which is harmless).

`filter [--dns [--resolver system]]` (add `--keep-hosts F` / `--drop-hosts F`, one host per line, to override). The filter drops:

| reason | meaning |
|---|---|
| empty-password, android-app, no-host | not usable as website logins |
| local, single-label, public-ip | localhost, `.local`, bare `nas`, raw server IPs |
| duplicate, already-in-apple | identical host + username + password |
| dns-dead | NXDOMAIN, or the host exists but has no address (via the chosen resolver). Timeouts never drop an entry |
| manual-drop | listed in `--drop-hosts` |

LAN IPs (10/8, 172.16/12, 192.168/16) and router hostnames (`fritz.box`, `routerlogin.net`, …) are **always kept**. `keep:apple-conflict` marks entries where Keychain already has the same host + username with a different password. Apple **will skip these** on import; `reconcile` catches them later.

**Gate:** summarise the counts in a table, list the non-obvious drops (single-label, public-ip, dns-dead) as host + username, and ask whether to keep any (e.g. old servers still running, a NAS). Re-run with `--keep-hosts` if needed.

### 4. Import (user)
Passwords app → File → Import Passwords → `import.csv` from the work dir (⌘⇧G to paste the path). Apple's list of skipped items is informational only. Don't parse it; step 5 is the real check.

### 5. Reconcile
User exports Apple Passwords again → `ingest` (now becomes `apple-after.csv`) → `reconcile`. Every imported entry is classified:

| state | preserved? |
|---|---|
| ok | yes, exact match |
| merged | yes. Entry had no username; Apple folded it into one with the same password on that site |
| skipped-different-password | **no.** Apple kept its own password |
| stored-under-other-username | **no.** The password is there, but not for this username |
| not-found | **no** |

### 6. Back up what wasn't preserved
If `unpreserved.csv` has rows, ask where they go:
- **Encrypted backup (default):** `backup --out ~/Documents/chrome-unpreserved-YYYYMMDD.csv.age --identity <age key file>`. It must print `roundtrip OK`. With only `--recipient`, tell the user to decrypt it once before wiping.
- **Tagged re-import (no age):** `tagged` → user imports `tagged.csv`. Entries arrive with `(chrome)` appended to the username; the user searches "(chrome)", tests each login and deletes the wrong version.
- **Drop:** only if the user says the Keychain versions are current.

**Gate:** report the final accounting: ok + merged + backed up = everything kept, plus the dropped count. Only then go to the wipe.

### 7. Wipe the browser (user, confirm first)
Confirm explicitly. Warn that with browser sync on, "Delete all Google Password Manager data" also clears the Google account's passwords on other devices (Android etc.). Menu path: `chrome://password-manager/settings` → Delete all data.

### 8. Clean up
`cleanup` moves the whole work dir to the Trash. Then run `leftovers`: it lists any other password exports still in `~/Downloads` (e.g. `Passwords 2.csv` from a repeated export), by file name only; after the user confirms, `leftovers --trash`. Tell the user to empty the Trash, point them to Passwords app → Security for the compromised and reused passwords Apple flags there, and give the backup's path and its decrypt command: `age -d -i <key> <file>`.

## References
- `references/apple-import-quirks.md`: Apple import behaviour, CSV formats, export locations per browser, DNS caveats.
- `scripts/selftest.sh`: synthetic end-to-end run with a simulated Apple import. Run it after changing the script.
