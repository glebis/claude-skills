---
name: agency-docs-updater
description: End-to-end pipeline for publishing Claude Code lab meetings. Accepts optional args: date (YYYYMMDD, "yesterday", "today") and lab number (e.g. "04"). Flags: no-edit (video editing is on by default), factcheck / no-factcheck, fresh (ignore an earlier run). Resumes an earlier failed or interrupted run of the same meeting from its run log. Examples: "yesterday 04", "20260420 05", "04" (today, lab 04), "" (today, auto-detect lab).
---

# Agency Docs Updater

Execute ALL steps automatically in sequence. Only pause if a step fails and cannot be recovered. Read `references/learnings.md` before starting for known pitfalls and the incidents behind these rules.

**Dependencies** (verify these exist before running): the `zoom`, `fathom`, `nano-banana` and `calendar-sync` skills, and [youtube-uploader](https://github.com/glebis/youtube-uploader) (processing, upload, YouTube auth).

**Other jobs:** changing a script, adding a lab, or auditing/backfilling many past meetings → read `references/maintenance.md` instead of running this pipeline.

## Step 0: Parse Arguments & Load Config

Load `.env` from the skill root (documented in `.env.example`). Then split `args` by whitespace:
- 8-digit token (`YYYYMMDD`) → `DATE`; "yesterday" → `$(date -v-1d +%Y%m%d)`; "today" or missing → `$(date +%Y%m%d)`
- 2-digit token (`NN`) or `lab-NN` → `LAB_FILTER`
- slug token (e.g. `ai-design`, `claude-code`) → `LAB_SLUG` (overrides env)
- `no-edit` → `EDIT_VIDEO=0` (skip Step 3-pre). **Editing is ON by default**; only this explicit token turns it off
- `factcheck` / `no-factcheck` (or prose like "do not run claude-code-guide") → `FACTCHECK=yes|no`, overriding the Step 4 gate
- `fresh` → ignore an earlier run's state for this meeting (Step 0b) and start over

```bash
VAULT_DIR="${VAULT_DIR:-$HOME/Brains/brain}"
DOCS_SITE_DIR="${DOCS_SITE_DIR:-$HOME/Sites/agency-docs}"
YOUTUBE_UPLOADER_DIR="${YOUTUBE_UPLOADER_DIR:-$HOME/ai_projects/youtube-uploader}"
SKILLS_REPO_DIR="${SKILLS_REPO_DIR:-$HOME/ai_projects/claude-skills}"
SKILLS_LOCAL_DIR="${SKILLS_LOCAL_DIR:-$HOME/.claude/skills}"
ZOOM_CREDENTIALS_DIR="${ZOOM_CREDENTIALS_DIR:-$HOME/.zoom_credentials}"
PRESENTATIONS_DIR="${PRESENTATIONS_DIR:-$HOME/ai_projects/claude-code-lab}"
GITHUB_REPO="${GITHUB_REPO:-glebis/agency-docs}"
SITE_DOMAIN="${SITE_DOMAIN:-agency-lab.glebkalinin.com}"
LAB_SLUG="${LAB_SLUG:-claude-code}"
LAB_TITLE="${LAB_TITLE:-$(echo $LAB_SLUG | tr '-' ' ' | awk '{for(i=1;i<=NF;i++) $i=toupper(substr($i,1,1)) substr($i,2)}1' | sed 's/^Ai /AI /')}"  # "Claude Code", "AI Design"
S=${SKILLS_LOCAL_DIR}/agency-docs-updater/scripts   # every script below
YT_PY=${YOUTUBE_UPLOADER_DIR}/.venv/bin/python; [ -x "$YT_PY" ] || YT_PY=python3   # same choice as preflight
```

### Step 0a: Preflight

```bash
bash $S/preflight.sh
```
Checks uploader Python deps, Playwright/chromium and the Groq key. Hard blockers (deps/Playwright) exit non-zero with the exact fix command: run it, then re-run preflight. A dead Groq key is a soft warning: ask for a new one (learnings "Dead API keys"); without it, supply title/description/tags manually (build a `VideoConfig`, call `upload.py` directly, then set the thumbnail and playlist separately).

### Step 0b: Run state: resume an earlier run, log every step (REQUIRED)

As soon as Step 1 gives `DATE`, `LAB_SLUG` and `LAB_NUMBER`:
```bash
RS=$S/run_state.py   # executable; "python3 …" in a var won't word-split in zsh
RUN_KEY=${DATE}-${LAB_SLUG}-${LAB_NUMBER}      # `fresh` in args → new key suffix: ${RUN_KEY}-2
$RS start $RUN_KEY --video-name ${VIDEO_NAME} --vault ${VAULT_DIR}
# → new run | RESUMING earlier run; done steps; FAILED/INTERRUPTED steps; probe notes; vars; resume → <step>
```
- `start` probes `${VIDEO_NAME}.mp4` / `.edited.mp4` with ffprobe. A file that exists but can't be read (dead download or encode) reopens that step, even if the log says it finished. Trust the files, not the log.
- **Resume from the printed step.** Re-read stored values (`$RS get $RUN_KEY video_id`, `commit`, `meeting_number`, `edl`, `summary`) instead of recomputing them.
- Wrap every step: `$RS step $RUN_KEY <step> started` before, and `done` (with `--set key=value` for anything later steps need) or `failed --note "<error>"` after. Use `skipped --note why` for steps that don't apply. Step ids: `transcript download edit_analyze edit_apply upload verify thumbnail summary youtube_meta mdx aggregations build commit deploy browser publish_flag announce zoom_delete`.
- A step left `started` by a session that died shows as INTERRUPTED: check what it got to (partial files, a half-pushed commit, an upload already on YouTube) before redoing it.
- State and log: `runs/<key>/state.json` + `run.log` in the skill root (or `AGENCY_RUNS_DIR`). `$RS list` shows recent runs.

**Duplicate check: another session may have published this meeting.** Run it at the start (once Step 1 gives the layout) AND again right before every outward-facing step (upload, push, announce), including on resume:
```bash
git -C ${DOCS_SITE_DIR} fetch -q origin main && \
  git -C ${DOCS_SITE_DIR} show origin/main:${MEETINGS_DIR}/${MEETING_NUMBER}.mdx | grep publication_status
ls ~/ai_projects/pibot/data/publication-receipts/ | grep -- "--${MEETING_NUMBER}-"   # names start with the cohort
```
Also look in the YouTube playlist for a video of this meeting. If it is already published, stop and report. Never re-upload or re-announce.

## Step 1: Find Fathom Transcript

```bash
python3 $S/find_transcript.py ${DATE} [--slug ${LAB_SLUG}] [--lab ${LAB_FILTER}] --json
# → {"path": ".../Sessions/20261010-goal-driven-ai-01.md", "slug": "goal-driven-ai", "lab": "01"}
```
Use its `slug` as `LAB_SLUG` and `lab` as `LAB_NUMBER` (pass `--lab` to `update_meeting_doc.py` too).

If missing: run `${SKILLS_LOCAL_DIR}/calendar-sync/sync.sh` and re-check. **Still nothing, or the recording is much shorter than the meeting, or it is split into several files?** Read `references/recording-sources.md` before stopping: a meeting without a Fathom recording is a normal case.

Extract from YAML frontmatter and store:
- `FATHOM_FILE`, `SHARE_URL`, `MEETING_TITLE`, `DATE`, `LAB_NUMBER`
- `VIDEO_NAME` = `${DATE}-${LAB_SLUG}-lab-${LAB_NUMBER}`
- `TRANSCRIPT_LANG` = auto-detect from first ~50 lines (Cyrillic ratio > 0.3 → `ru`, else `en`)

**Resolve the lab layout FIRST.** Paths, page URLs and playlist names differ per lab. Never build them by hand:
```bash
python3 $S/lab_layout.py ${LAB_SLUG} --lab ${LAB_NUMBER} --meeting ${MEETING_NUMBER} --json
```
| field | use |
|---|---|
| `meetings_dir` | `MEETINGS_DIR`, relative to `DOCS_SITE_DIR` |
| `page_url` | `PAGE_URL` in Steps 4b, 8, 10 |
| `playlist`, `lang` | Step 4b playlist name; summary/MDX language |
| `thumbnail_style`, `brand`, `cover_formats` | Step 3b |
| `preserve_placeholder_frontmatter` | the page has curated frontmatter (`toolkit:`): merge, never overwrite |
| `preserve_placeholder_body` | the page has a curated plan and slides link: insert sections, never regenerate |
| `registered` | `false` → legacy paths were guessed: add the lab to `labs.json`, don't improvise paths |

**Determine `MEETING_NUMBER`** (zero-padded, e.g. `04`): look in `${DOCS_SITE_DIR}/${MEETINGS_DIR}/` for a placeholder with the meeting's date and use its number. Only if there is none, check file sizes to find the next empty slot.

## Step 2: Download Video

Skip if `${VAULT_DIR}/${VIDEO_NAME}.mp4` exists, is > 1MB and passed the Step 0b probe. Check free disk first (`df -h ~`; want ≥ 15 GB): a full disk kills downloads and encodes halfway.

```bash
python3 ${SKILLS_REPO_DIR}/zoom/scripts/zoom_meetings.py recordings \
  --start ${DATE:0:4}-${DATE:4:2}-${DATE:6:2} \
  --end $(date -j -v+1d -f %Y%m%d ${DATE} +%Y-%m-%d) \
  --show-downloads 2>&1
# find the MP4 URL (and the TRANSCRIPT/.vtt, for Step 3-pre), then:
TOK=$(python3 -c "import json,pathlib; print(json.load(open(pathlib.Path('${ZOOM_CREDENTIALS_DIR}')/'oauth_token.json'))['access_token'])")
curl -L -H "Authorization: Bearer ${TOK}" -o ${VAULT_DIR}/${VIDEO_NAME}.mp4 "${MP4_DOWNLOAD_URL}"
```
More than one MP4 for the meeting means Zoom split it: take ALL segments (`references/recording-sources.md`). Zoom needs ~15 min after a meeting, and 2 h or more for a long one. If the API returns no recordings, wait and retry before falling back to Fathom (command in `references/recording-sources.md`).

## Step 3: Edit and Upload to YouTube

### Step 3-pre: Edit the recording (silences, pauses, context)

**On by default. Never upload the raw recording** unless args contain `no-edit`. The edit removes dead air, pauses, frozen-screen silences, exercise time and breaks, and keeps demos where the screen is moving. Choosing between transcripts, a manual cut, or an odd analyzer result → `references/video-editing.md`.

**1. Get a timestamped transcript.** Priority: Zoom VTT of the same recording (exact) → Fathom JSON (`FathomClient.get_transcript(id)`, offset estimated) → none (`audio + screen` only). The vault Fathom `.md` has no timestamps, so it can't be used. Never cut by Wispr Flow's clock: it skips paused time.

**2. Analyze** (~5–10 min for 2 h; run in background):
```bash
python3 $S/edit_video.py analyze ${VAULT_DIR}/${VIDEO_NAME}.mp4 \
  --transcript <zoom.vtt|fathom.json> -o ${SCRATCHPAD}/${VIDEO_NAME}.edl.json
```
It prints an edit plan and a **Needs review** table. If the `offset` line shows a match below 40%, the transcript is misaligned: drop to `--offset 0` or use the VTT.

**3. Review (you, not the script).** Read `before`/`after` in the EDL for each review row and edit `approved` in the JSON:
- `exercise`: cut, unless the host talks participants through it (then `approved: false`).
- `demo` > 60 s: keep the head and tail unless the wait itself is the lesson.
- `tech`: approve only a genuine "can you see my screen?" exchange; never a rhetorical «секундочку».
- **Intro: always add this cut yourself**, because the analyzer keeps talked-through sound checks and small talk. Read the first ~3 min of the transcript, add one action `{"start":0,"end":T,"class":"editorial","remove":[0,T],"approved":true}` up to the host's first real lesson sentence, and drop EDL actions that end before `T`. Choose `T` inside a silence (`ffmpeg -ss … -af silencedetect=n=-35dB:d=0.15`), then transcribe 6 s from `T` (Groq Whisper) to check it starts on the right words.
- `lesson_start_review: true` from `detect_lesson_start.py` means read the context; never auto-trim.
- A spoken instruction to the agent («технические заминки вырежем», «агент, вырежи…») is an explicit cut request.
- If the plan removes > 35%, look at it again before raising `--max-remove`.

**4. Apply:**
```bash
python3 $S/edit_video.py apply ${VAULT_DIR}/${VIDEO_NAME}.mp4 \
  ${SCRATCHPAD}/${VIDEO_NAME}.edl.json -o ${VAULT_DIR}/${VIDEO_NAME}.edited.mp4
```

**5. Timestamps after editing.** Source times no longer match. Never remap them: re-transcribe with `GROQ_API_KEY=… python3 $S/transcribe_cut.py EDITED.mp4 -o edited.json --slug ${LAB_SLUG}`. Take YouTube chapters (`detect_lesson_start.py` on the new transcript: `0:00 Начало` / `MM:SS Презентация`) and publication transcript timecodes from that.

### Upload

Run the Step 0b duplicate check, and compare durations: the edit should be roughly the meeting length minus ~15%. Much shorter means a missing segment.

```bash
UPLOAD_NAME=${VIDEO_NAME}.edited      # with no-edit only: UPLOAD_NAME=${VIDEO_NAME}
UPLOAD_FILE=${VAULT_DIR}/${UPLOAD_NAME}.mp4
cd ${YOUTUBE_UPLOADER_DIR} && \
python3 process_video.py \
  --video ${UPLOAD_FILE} \
  --fathom-transcript ${FATHOM_FILE} \
  --title "${MEETING_TITLE}" \
  --upload
```
Run with `run_in_background: true` (10-30 min). On failure: `--resume-from upload`. **Start Step 4 in parallel**: the summary doesn't depend on the YouTube URL.

Extract `YOUTUBE_URL` from stdout (`✓ YouTube video: ...`) or `processed/metadata/${UPLOAD_NAME}.json` (the uploader names its files after the uploaded file), and `VIDEO_ID` from the URL.

### Step 3a: Verify Upload (REQUIRED)

Uploads can silently fail processing or be auto-deleted by YouTube. This check also **trashes the local recordings, but only when it fully passes** (run in background; a 2 h video takes ~10 min to process):

```bash
UPLOAD_SECONDS=$(ffprobe -v error -show_entries format=duration -of csv=p=0 ${UPLOAD_FILE})
$RS step $RUN_KEY upload done --set video_id=${VIDEO_ID} --set upload_seconds=${UPLOAD_SECONDS}
$YT_PY $S/verify_upload.py ${VIDEO_ID} \
  --uploaded ${UPLOAD_FILE} \
  --trash ${VAULT_DIR}/${VIDEO_NAME}.mp4 ${UPLOAD_FILE}   # every local copy, incl. split parts
```
"Fully passes" = not rejected/failed, `uploadStatus=processed` AND `processingStatus=succeeded`, and YouTube's duration matches `--uploaded` within 5 s. Files go to the Trash via `trash`, never `rm`. Record `upload_seconds` first, as above: the script doesn't print it, and Step 3aa needs it once the file is in the Trash.

| exit | meaning | next |
|---|---|---|
| 0 | verified; files trashed | proceed |
| 2 | still processing after `--wait` (default 1200 s); files kept | continue Steps 3b/4/4b; re-run this before marking the meeting published |
| 1 | rejected, failed, or wrong duration; files kept | `trash processed/metadata/${UPLOAD_NAME}.json`, re-upload with `--resume-from upload` (or upload the right file), re-verify |

Do NOT proceed to MDX or thumbnail steps with a VIDEO_ID that exited 1. If you re-cut after a pass, the files are in the Trash; Zoom cloud keeps the original until Step 3aa.

### Step 3aa: Delete the Zoom cloud recording (only after the verified pass)

Only once `verify_upload.py` exited **0** (or a later re-run did, after an exit 2). This is the last copy we still control, so the script re-runs the same gate itself and refuses otherwise:

```bash
$YT_PY $S/delete_zoom_recording.py \
  --video-id ${VIDEO_ID} --expected-duration $($RS get $RUN_KEY upload_seconds) --date ${DATE:0:4}-${DATE:4:2}-${DATE:6:2} --dry-run
# then without --dry-run
```
- `--expected-duration` = the local cut's own length, because the file is already in the Trash. If the file is still there, pass `--uploaded ${UPLOAD_FILE}` instead. If the length was never recorded, run ffprobe on the copy in the Trash. Never use YouTube's own duration: the check would then always pass.
- `--trash` moves the recording to Zoom's trash (recoverable 30 days) instead of deleting it permanently.
- Several recordings around that date → the script prints them and exits 2; re-run with `--uuid`.
- Exits: 0 deleted/would delete · 1 upload not verified, nothing deleted · 2 recording not found/ambiguous · 3 Zoom API error.
- Uses the Server-to-Server app in `~/.zoom_credentials/credentials.json`. A "does not contain scopes" error means `oauth_token.json` was used: that app is read-only.

Never delete before the gate passes (e.g. while the upload is still `uploaded`, when processing can still fail). Skip this step only when the meeting was not recorded in Zoom at all.

### Step 3b: Lab-Style Thumbnail (REQUIRED)

**Always run this step.** The generic thumbnail from `process_video.py` is NOT acceptable for publishing. Needs `VIDEO_ID`. Follow the guide for the layout's `thumbnail_style`:
- `brand` → `references/brand-covers.md` (`$S/brand_cover.py render ${BRAND} …`, all `cover_formats`). No Nano Banana and no recolour unless the composition needs a generated layer.
- `claude-code` (default) → `references/thumbnail-guide.md` (Nano Banana overlay, temporary copy of the template, Playwright render at 1280×720).
- `site-token` (GDD, legacy) → manual, from `${DOCS_SITE_DIR}/design.tokens.json` (learnings, "GDD / non-standard lab layouts"). Better: migrate by writing a `brands/` profile.

For every style: inspect the rendered image (Read tool) before uploading it to `VIDEO_ID` (upload snippet: `references/thumbnail-guide.md` §5).

## Step 4: Generate Fact-Checked Summary

Read `${FATHOM_FILE}`. Generate a structured summary **in `${TRANSCRIPT_LANG}`**:
- `##` section headers, bullet points, code examples where relevant; technical terms in English (MCP, Skills, Claude Code, etc.)
- **Exclude personal scheduling details**
- **Exclude operator/pipeline notes**: recording source, trimming, encoding, transcript synchronization, upload retries and other production mechanics belong only in the internal Pipeline Report, never in the published summary or meeting page
- Verify proper nouns (products, companies, people) against authoritative project context or explicit user corrections; do not trust ASR/LLM normalization
- Escape `<`, `>`, and bare `{`: they break MDX compilation

**Fact-check only when Claude matters to the meeting.** Gate it first:
```bash
python3 $S/factcheck_gate.py ${FATHOM_FILE} --slug ${LAB_SLUG} [--force ${FACTCHECK}]
# exit 0 "RUN  …"  Claude is the subject, or used extensively (≥ 3 mentions/1k words or ≥ 40 in total)
# exit 3 "SKIP …"
```
An explicit user argument always wins. On RUN, fact-check the summary's Claude / Claude Code feature claims with the `claude-code-guide` subagent (skip if it's not accessible). On SKIP, don't spawn it. Log the decision: `$RS step $RUN_KEY summary done --note "<gate line>"`. Save the corrected summary to the scratchpad as `summary.md`.

## Step 4b: Update YouTube Metadata

**After both Step 3 and Step 4 complete.** Read `references/youtube-api.md` for the description templates and API snippets. Write the description from the summary, using the `${TRANSCRIPT_LANG}` template. Do NOT mix languages in one description.

Meeting page URL: `https://${SITE_DOMAIN}${PAGE_URL}`, from `lab_layout.py`. Never build it by hand: the guess 404s for some labs.

Update title, description and tags, then add the video to the layout's `playlist`: search the full playlist list by exact name first; create it unlisted only if missing.

## Step 5: Generate MDX

**Work in a temp worktree from `origin/main`, for Steps 5, 9 and 6.** Other sessions work in the shared checkout: never stash, rebase or switch branches there.
```bash
cd ${DOCS_SITE_DIR} && git fetch -q origin main
W=${SCRATCHPAD}/agency-main && git worktree add -q --detach $W origin/main
# build prerequisites the worktree lacks (all gitignored): reuse deps only if lockfiles match and
# node_modules/.bin exists, else `npm ci` in $W; a prod build fails without the Clerk key in .env.production.local
[ -d node_modules/.bin ] && cmp -s $W/package-lock.json package-lock.json && ln -s ${DOCS_SITE_DIR}/node_modules $W/node_modules
ln -s ${DOCS_SITE_DIR}/.env.production.local $W/.env.production.local

DOCS_SITE_DIR=$W LAB_SLUG=${LAB_SLUG} python3 $S/update_meeting_doc.py \
  ${FATHOM_FILE} "${YOUTUBE_URL}" ${SCRATCHPAD}/summary.md --lab ${LAB_NUMBER} -n ${MEETING_NUMBER} --update
```
Add `-l en` when `TRANSCRIPT_LANG=en`; otherwise the script machine-translates the summary into Russian.

**Existing pages are merged, never overwritten.** The script owns only three managed blocks, `{/* agency:recording|summary|transcript */}`; everything else stays byte for byte, and frontmatter is filled only where a value is a placeholder. Re-runs are idempotent. Useful flags: `--title/--description` (fill placeholders), `--transcript-url`, `--dry-run` (print diff). `--overwrite` is the old destructive rewrite; use it only for a page known to be junk.

**If `${MEETING_NUMBER}.mdx` doesn't exist yet** (no placeholder), or you used `--overwrite`, or the page isn't in `meetings/` (advanced track): read `references/new-meeting-page.md` first.

**After running**:
1. No frontmatter placeholders left (`[Название встречи]`, `[Краткое описание встречи]`, `[Дата встречи]`)
2. If `TRANSCRIPT_LANG=en`, the whole page uses English labels; rewrite any mixed-language output
3. Presentation: look in `${PRESENTATIONS_DIR}/presentations/lab-${LAB_NUMBER}/` and `${PRESENTATIONS_DIR}/lesson-generator/` for files matching `${DATE}` (`PRESENTATIONS_DIR` is per lab; skip if unset for the slug). If found, copy to `$W/public/${DATE}-${LAB_SLUG}-lab-${LAB_NUMBER}.html` and link it in the MDX
4. Search the MDX for operator/pipeline notes (see Step 4) and remove them before publication
5. Search the MDX, public transcript, YouTube metadata and thumbnail copy for known ASR variants of corrected proper nouns; use the canonical spelling on every public surface
6. Run Step 9 now, then build once for both: `DOCS_SITE_DIR=$W bash $S/safe_build.sh`. It must pass before Step 6 (it clears a corrupt `.next` and retries once)

## Step 6: Commit and Push

**Run the guard first, and stop if it fails:**
```bash
bash $S/publish_preflight.sh
```
It refuses when the shared checkout isn't on `main` or has commits not on `origin/main`: production may be running that branch, and a push to `main` would roll it back. On a STOP, show the user the branch, the commits and production's source, and ask. Production must be deploying from `main` for this to be safe: the guard prints production's created time next to `origin/main`'s last commit, and they should be seconds apart.

Then repeat the Step 0b duplicate check. Only stage pipeline files, never `git add .`:
```bash
cd $W && git add ${MEETINGS_DIR}/${MEETING_NUMBER}.mdx content/docs/database.mdx content/docs/glossary.mdx \
  content/docs/library.mdx public/data/meetings.json .agency-glossary.json   # + the deck/transcript, if you added one
git commit -m "Add ${LAB_TITLE} Lab ${LAB_NUMBER} Meeting ${MEETING_NUMBER}"
git fetch -q origin main && git merge-base --is-ancestor origin/main HEAD && git push origin HEAD:refs/heads/main
COMMIT_HASH=$(git rev-parse HEAD)   # read it in $W, not in the shared checkout
```
If the ancestor check fails, `main` moved: rebase inside `$W`, rebuild, retry. Never force-push. Keep `$W` for Step 8a.

## Step 7: Wait for Vercel Deploy

```bash
TIMEOUT=300; ELAPSED=0
until [ "$(gh api repos/${GITHUB_REPO}/commits/${COMMIT_HASH}/status --jq '.state' 2>/dev/null || echo 'pending')" != "pending" ]; do
  sleep 15; ELAPSED=$((ELAPSED+15))
  [ "$ELAPSED" -ge "$TIMEOUT" ] && echo "Deploy timeout after ${TIMEOUT}s" && break
done
DEPLOY_STATE=$(gh api repos/${GITHUB_REPO}/commits/${COMMIT_HASH}/status --jq '.state')
echo "Deploy state: ${DEPLOY_STATE}"
```
Run with `run_in_background: true`. If state is `failure` or `error`: check Vercel logs (`vercel logs`), fix locally, re-push, restart this step. Still `pending` after the timeout is usually a queue (`vercel ls`), not a failure: keep waiting.

## Step 8: Verify in Browser

Open `https://${SITE_DOMAIN}${PAGE_URL}` in a logged-in browser (chrome automation tools or manually; meeting pages 404 for anonymous requests). Verify the YouTube embed is visible. If not: check VIDEO_ID, wait for YouTube processing, or re-upload.

### Step 8a: Mark the meeting published (explicit gate)

Only once the page is deployed AND the recording is processed and embeddable (`verify_upload.py` exit 0):
```bash
python3 $S/merge_meeting_doc.py $W/${MEETINGS_DIR}/${MEETING_NUMBER}.mdx --set publication_status=published --set published_at=<ISO with offset, now>
```
Commit and push this file from `$W` as in Step 6 (guard, duplicate check, ancestor check), wait for the deploy (Step 7), then `git -C ${DOCS_SITE_DIR} worktree remove --force $W`.

The curriculum feed (`/api/curriculum/<cohort>`) treats everything else as `draft`. PiBot's `LabPublicationSync` watches it and composes personalized participant follow-ups for published meetings, so this flag has effects beyond the site. Never set it before the recording works, and never to force an announcement.

## Step 9: Rebuild Site-Wide Aggregations

Run after Step 5 and before the Step 6 commit, in the same worktree. Regenerates the database, glossary and link library from **all** meetings:
```bash
DOCS_SITE_DIR=$W python3 $S/rebuild_aggregations.py
```
It writes `content/docs/{database,glossary,library}.mdx`, `public/data/meetings.json` and `.agency-glossary.json`; don't hand-edit the MDX pages.

For each term under `→ N NEW term(s) need definitions`, write a one-line definition into `$W/.agency-glossary.json` (technical terms in English; otherwise match the page language), then re-run the script. Leave already-defined terms untouched: the store is the source of truth.

If you commit the aggregations separately, use the Step 6 guard, staging list and push, build first, and finish before Step 7's deploy wait.

## Step 10: Announce the Published Recording via the Lab Bot (REQUIRED)

After the final deployment, browser verification and Step 8a, announce the recording and materials through the lab's Telegram bot. This is part of publication, not a separate reminder. Read `references/bot-announcement.md` first and follow its verification, authorization and duplicate-prevention rules. Do not send on a build success, transcript completion, draft page, or unverified deployment alone. If the destination or authorization is missing, prepare the complete draft and ask only for that decision through cenno.

```bash
cd ~/ai_projects/pibot && OPENAI_API_KEY= SOPS_AGE_KEY_FILE=$HOME/.config/sops/age/keys.txt \
  npx tsx $S/announce_publication.ts --chat ${LAB_ANNOUNCE_CHAT_ID} \
  --meeting ${MEETING_NUMBER} --recording "${YOUTUBE_URL}" --lead "<one sentence: what the meeting did>" --published-at <ISO> \
  [--feed <layout feed_cohort> --page <layout page_url> --heading "<title>"]   # second tracks, e.g. the advanced group
```
The sender verifies the bot, writes a pending receipt before sending, and re-checks the LIVE feed. Exit 2 = a receipt exists: reconcile, never resend. Exit 4 = send failed, receipt left pending: check the chat before anything else. Exit 5 = the feed doesn't say `published`: wait for the redeploy or fix the gate; never bypass it.

Goal-Driven AI 01 posts as **@agency_lab_companion_bot** to **Goal-Driven AI 01 — Чат**. Other labs need their own verified bot and destination; never reuse this cohort's chat by default. Record the message link in the Pipeline Report.

## Pipeline Report

After completion, report: run key + `runs/<key>/run.log` path and whether this run resumed an earlier one (from which step), Fathom path, video path, YouTube URL, MDX path, commit hash, deploy status, embed verification, Zoom recording status, and the aggregation rebuild (meeting count, any new glossary terms defined). Include bot announcement status, destination, and verified Telegram message link (or the exact blocking reason).
