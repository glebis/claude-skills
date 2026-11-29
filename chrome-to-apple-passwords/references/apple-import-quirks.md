# Apple Passwords import: observed behaviour

Observed on macOS 15–26 Passwords app, importing a filtered Chrome CSV of ~570 rows.

## Import skips; it doesn't merge
- If an item with the same **site + username** already exists, the import skips it ("Already have item for <site> (<user>)") and **keeps Apple's password**. No prompt, no conflict UI.
- This also applies **within the import file**: two rows with the same site + username but different passwords → the first wins, the second is skipped.
- "Same site" is broader than the exact host: some skips happened where Keychain only had the entry under a related host of the same domain.
- The list of skipped items it shows was **incomplete** in testing (about 4 skips weren't listed). Always compare the before and after exports (`reconcile`) instead of relying on that list.

## Entries with no username are merged
A row with an empty username whose password already exists on the same site is absorbed into that item. `reconcile` reports these as `merged` (preserved).

## Placeholder username
Items with no username appear in Apple's skip messages with the site name in the username position (e.g. `creativelive.com (www.creativelive.com)`).

## CSV formats
| Source | Header |
|---|---|
| Chromium export | `name,url,username,password,note` |
| Apple export / import | `Title,URL,Username,Password,Notes,OTPAuth` |

Apple also accepts the Chromium header on import; the script writes Apple's format so `OTPAuth`/`Notes` columns line up.

## Export page per browser
| Browser | Password settings |
|---|---|
| Chrome / Chrome Beta | `chrome://password-manager/settings` |
| Edge | `edge://wallet/passwords` → Settings → Export |
| Brave | `brave://password-manager/settings` |
| Arc | Arc uses the Chrome format: Settings → Passwords → Export |
| Vivaldi | `vivaldi://password-manager/settings` |

Menus move between versions; if a path is wrong, look for "Export passwords" in the browser's password manager settings.

## Wipe
Sync scope: Chrome's "Delete all Google Password Manager data" acts on the Google account, not just the profile. Chromium browsers without Google sync only clear locally.

## Why DNS checks run 4 at a time against 1.1.1.1
Resolving ~600 hosts with 32 parallel `getaddrinfo` calls marked ~8% of live domains (etsy.com, promethease.com…) as dead. The script now asks 1.1.1.1 with `dig` 4 at a time and only treats NXDOMAIN, or a host that exists but has no address, as dead; timeouts and SERVFAIL are kept. A dead subdomain (`secure1.store.apple.com`) usually means a dead login form, not a dead account: the parent site's login normally covers it.

## Why router / LAN logins get special handling
They fail every junk heuristic (bare IPs, single labels, unresolvable from outside the home network) yet are exactly what people need to keep. Python's `ipaddress.is_private` is not used because it also covers TEST-NET and other reserved ranges.
