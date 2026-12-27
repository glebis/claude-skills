# When the Fathom transcript or the Zoom recording is missing, short or split

Read this from Step 1 or 2 when `find_transcript.py` finds nothing after a calendar sync, when a recording is much shorter than the meeting, when Zoom returns several files, or when Zoom has no recording.

## No Fathom transcript

A meeting without a Fathom recording is a normal case (GDA 01 #02). Check in this order before stopping:

1. `icalBuddy eventsToday`: "No calendars." means calendar access was lost, so calendar-sync finding nothing proves nothing. calendar-sync also only processes TODAY; for an earlier date, rebuild the file through `FathomClient` (learnings, "Fathom / recording selection").
2. Zoom cloud for the video: `zoom_meetings.py recordings`.
3. Wispr Flow for the text: `flow.sqlite` Meetings + `meetings/<id>/refined.ndjson`.

Write `${VAULT_DIR}/Sessions/${DATE}-<vault_name>.md` from Wispr's refined text (`vault_names` per lab are in `labs.json`), with a frontmatter note on its source, late start and clock. `update_meeting_doc.py` does not require a Fathom URL. Don't attribute statements from Wispr speaker ids: they drift.

## Zoom is still processing

Usually ~15 min; a 2.5 h meeting took ~2 h 10 min. Meanwhile the file shows "processing", 0 MB and an empty `recording_end`. Publish the summary first and the video second rather than blocking: a page with an embed-less recording note stays a draft (never set `publication_status=published` before the recording works, SKILL Step 8a).

## No Zoom recording: Fathom fallback

```bash
cd ${VAULT_DIR} && python3 ${SKILLS_LOCAL_DIR}/fathom/scripts/download_video.py \
  "${SHARE_URL}" --output-name "${VIDEO_NAME}"
```
It needs about twice the video size in free space, and deletes its partial files on failure. With no Zoom recording, log `zoom_delete` as skipped.

## Short or split recordings

- Compare the recording's duration with the planned meeting length before publishing. If it is short, check Zoom, Fathom, the other cohort's Zoom account, and ask the host for a local recording.
- Zoom splits a meeting when recording stops and restarts. List files by `recording_start` and take ALL segments, never just the largest. Join them with a scale+pad concat re-encode (a stream copy fails if the resolution changed), then shift each later VTT by the exact duration of the parts before it.
- Pass every part to `verify_upload.py --trash`, so the local copies go together after a full pass.
