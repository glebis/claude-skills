# Video editing: choosing transcripts and handling odd cases

Read this from Step 3-pre when you have several transcripts to choose from, need a quick manual cut, or the analyzer's result looks wrong. The normal path and its review rules are in SKILL.md.

## Which transcript for what

| source | timing | text and proper nouns |
|---|---|---|
| Zoom VTT, same recording | exact; `zoom_meetings.py recordings --show-downloads` lists it as `TRANSCRIPT`/`.vtt` | often garbled |
| Fathom JSON (`FathomClient.get_transcript(id)`) | good; offset estimated automatically | tech terms and speaker labels unreliable |
| Wispr Flow | unusable for cuts: its clock skips paused time | best |
| Vault Fathom `.md` | none | same text as Fathom |

Compare candidates with `scripts/compare_transcripts.py A B`: it reports text-aligned clock steps, tech-term spelling and hallucinations. With no transcript at all, `analyze` works from audio and screen only and can't classify exercises, breaks or tech talk.

Let the offset auto-detect run. Pass `--offset 0` only when the match is below 40% or you know the clocks agree.

## Hand-added EDL actions

- `remove` is a `[start, end]` span, not a bool; `apply` crashes on a bool.
- Waiting with the screen shared reads as a "long demo wait". Replace it with one `editorial` cut up to the host's start phrase.
- When the host names a start time ("start from MM:SS"), use it as `T` for the intro cut.

## Lesson start

`detect_lesson_start.py` counts only the **host's** phrases (Fathom JSON speakers). `lesson_start_review: true` means a start later than 10 min: read the context and never auto-trim. A participant's «всем привет» at 16:31 once nearly cut the recording notice.

## After the edit

`transcribe_cut.py` passes the lab's `asr_glossary` (`labs.json`) as the Whisper prompt and drops known Whisper credit hallucinations. On GDA 01 it got "Ollama" right where Fathom and Wispr both failed.

The apply pass re-encodes once. Every cut lands inside silence, so there are no clicks, and A/V sync holds even for variable-frame-rate Zoom files.

## Quick manual fixes

`scripts/trim_leading_silence.sh` and `scripts/cut_spans.py --remove A-B` still work for a one-off trim. Save the result as `${VIDEO_NAME}.edited.mp4`, so the upload, verification and run state find it.
