#!/usr/bin/env python3
"""Delete the Zoom cloud recording of a meeting — only after the YouTube upload is fully verified.

The gate is the point of this script: a cloud recording is the last copy we control, so it is
deleted only when YouTube has the finished video AND its duration matches the local cut. Same
rule as verify_upload.py: uploadStatus == processed, processingStatus == succeeded, no
rejection, and YouTube duration within DURATION_TOLERANCE_S of --uploaded.

  # find the recording automatically by the meeting's start date
  python3 delete_zoom_recording.py --video-id VIDEO_ID --uploaded EDITED.mp4 --date 2026-11-29
  # pin exact recording when several share a topic/date
  python3 delete_zoom_recording.py --video-id VIDEO_ID --uploaded EDITED.mp4 --uuid cUOzMOCCRu2ebPmkwJqWnA==
  # see what would happen without deleting
  python3 delete_zoom_recording.py … --dry-run

Needs the Server-to-Server credentials (~/.zoom_credentials/credentials.json); the OAuth token
in oauth_token.json belongs to a different app and has no delete scope.

Exit codes: 0 deleted (or dry-run would delete) · 1 YouTube not verified, refused · 2 recording
not found · 3 Zoom API error / missing delete scope.
"""
import argparse
import json
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import requests

CREDENTIALS_DIR = Path.home() / ".zoom_credentials"
CREDENTIALS_FILE = CREDENTIALS_DIR / "credentials.json"
TOKEN_CACHE = CREDENTIALS_DIR / "token.json"
BASE_URL = "https://api.zoom.us/v2"
TOKEN_URL = "https://zoom.us/oauth/token"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_upload  # noqa: E402


def s2s_token():
    """Server-to-Server token (carries cloud_recording:delete:meeting_recording:admin)."""
    creds = json.loads(CREDENTIALS_FILE.read_text())
    try:
        cached = json.loads(TOKEN_CACHE.read_text())
        if cached.get("expires_at", 0) > time.time() + 300:
            return cached["access_token"]
    except (OSError, json.JSONDecodeError):
        pass
    r = requests.post(TOKEN_URL, auth=(creds["client_id"], creds["client_secret"]),
                      params={"grant_type": "account_credentials", "account_id": creds["account_id"]},
                      timeout=30)
    if not r.ok:
        raise SystemExit(f"✗ Zoom token error {r.status_code}: {r.text[:200]}")
    tok = r.json()["access_token"]
    TOKEN_CACHE.write_text(json.dumps({"access_token": tok,
                                       "expires_at": time.time() + r.json().get("expires_in", 3600)}))
    return tok


def pick_recordings(meetings, day):
    """Filter a recordings listing to those that started on `day` or the evening before
    (Zoom reports UTC, so a 09:00 Berlin meeting is the same UTC date, but a late-evening
    one is not). Pure, so it can be tested without the API."""
    wanted = {day.isoformat(), (day - timedelta(days=1)).isoformat()}
    return [m for m in meetings if (m.get("start_time") or "")[:10] in wanted]


def find_recording(token, day):
    """Recordings that started on `day` (local date of the meeting)."""
    frm = (day - timedelta(days=1)).isoformat()
    to = (day + timedelta(days=2)).isoformat()
    r = requests.get(f"{BASE_URL}/users/me/recordings", headers={"Authorization": f"Bearer {token}"},
                     params={"from": frm, "to": to, "page_size": 300}, timeout=30)
    if not r.ok:
        raise SystemExit(f"✗ Zoom list error {r.status_code}: {r.text[:200]}")
    return pick_recordings(r.json().get("meetings", []), day)


def yt_verified(video_id, uploaded, expected=None):
    """Full YouTube verification, reusing verify_upload's rules. Returns (ok, reason)."""
    dur = verify_upload.local_duration(uploaded) if uploaded else expected
    uploader = os.path.expanduser(os.environ.get("YOUTUBE_UPLOADER_DIR", "~/ai_projects/youtube-uploader"))
    cwd = os.getcwd()
    os.chdir(uploader)
    sys.path.insert(0, uploader)
    try:
        from auth import get_authenticated_service
        yt = get_authenticated_service()
        items = yt.videos().list(part="status,processingDetails,contentDetails",
                                 id=video_id).execute().get("items", [])
        if not items:
            return False, "fail: video not found on YouTube"
        state, why = verify_upload.assess(items[0], dur)
    finally:
        os.chdir(cwd)
    return state == "ok", f"{state}: {why}"


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--video-id", required=True, help="YouTube video id of the published upload")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--uploaded", help="local file that was uploaded (duration check)")
    src.add_argument("--expected-duration", type=float, metavar="SECONDS",
                     help="duration of the uploaded cut, as logged by the verify step, when the file is already in the Trash")
    ap.add_argument("--date", help="meeting date YYYY-MM-DD (used to find the recording)")
    ap.add_argument("--uuid", help="exact Zoom recording UUID (overrides --date)")
    ap.add_argument("--dry-run", action="store_true", help="verify only, delete nothing")
    ap.add_argument("--trash", action="store_true",
                    help="move to Zoom's trash (recoverable for 30 days) instead of deleting permanently")
    a = ap.parse_args()

    ok, why = yt_verified(a.video_id, a.uploaded, a.expected_duration)
    print(f"YouTube {a.video_id}: {why}")
    if not ok:
        hint = " (still processing — re-run later)" if why.startswith("wait") else ""
        print(f"✗ Refusing to delete the Zoom recording: upload not fully verified{hint}.")
        return 1

    token = s2s_token()

    if a.uuid:
        targets = [{"uuid": a.uuid, "topic": "(pinned uuid)", "recording_count": None}]
    else:
        if not a.date:
            print("✗ Need --date or --uuid to locate the recording.")
            return 2
        day = date.fromisoformat(a.date)
        targets = find_recording(token, day)
        if not targets:
            print(f"✗ No Zoom recording found around {a.date}")
            return 2
        if len(targets) > 1:
            print(f"ℹ {len(targets)} recordings around {a.date}:")
            for m in targets:
                print(f"   uuid={m.get('uuid')}  {m.get('start_time')}  {m.get('topic')}")
            print("  re-run with --uuid <one of the above>")
            return 2

    m = targets[0]
    print(f"Zoom recording: {m.get('topic')} · {m.get('start_time')} · {m.get('recording_count')} files"
          f" · uuid={m.get('uuid')}")

    if a.dry_run:
        print("✓ dry-run: would " + ("trash" if a.trash else "delete") + " the cloud recording")
        return 0

    uuid = m["uuid"]
    if "/" in uuid or "=" in uuid or "+" in uuid:
        uuid = quote(uuid, safe="")   # single-encode: Zoom accepts %2F and %3D%3D (verified 2026-11-30)
    r = requests.delete(f"{BASE_URL}/meetings/{uuid}/recordings",
                        headers={"Authorization": f"Bearer {token}"},
                        params={"action": "trash" if a.trash else "delete"}, timeout=120)
    if r.status_code == 204:
        print("✓ Zoom cloud recording " + ("moved to Zoom trash (30 days)" if a.trash else "deleted"))
        return 0
    print(f"✗ Zoom delete failed {r.status_code}: {r.text[:300]}")
    return 3


if __name__ == "__main__":
    sys.exit(main())
