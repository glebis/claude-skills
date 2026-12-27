# Maintaining this skill

## Evals

After changing any script or this skill's paths, run `python3 evals/run_evals.py`. `--fast` skips the long encodes; `--only state` covers run state, resume and the fact-check gate; groups: `edit,merge,cover,layout,upload,zoom,state`.

**Not fully offline:** `layout_announce_refuses_resend` runs the real sender `announce_publication.ts` from the PiBot checkout and expects the live feed to block goal-driven-ai-01-advanced 02. That meeting has been `published` since, so the gate no longer blocks it: the case fails, and the sender goes on to decrypt credentials and try a send to a dummy chat ID. Skip the `layout` group, or that case, until it uses a stubbed feed.

Fixtures are synthesized: a lesson clip with known lead/pause/exercise/demo/dead-air spans plus a VTT, a VFR flash+beep sync probe, and a curated meeting page (`evals/fixtures/curated-meeting.mdx`). When a real run surprises you, add a `case_<group>_<name>` that reproduces it before fixing.

## Adding a lab

Register it in `labs.json`; `lab_layout.py`, `update_meeting_doc.py` and `rebuild_aggregations.py` all resolve through it. An unregistered slug falls back to the legacy `{slug}-internal-{lab}` scheme with a warning, which gives wrong paths and dead links for new labs. Naming differs per lab, so set `vault_names` (transcript file patterns) too. For a lab with its own site tokens, add a `brands/` profile (`brand-covers.md`). The bot destination needs its own verified mapping (`bot-announcement.md`).

## Repo-wide jobs across past meetings

Auditing every page for broken embeds or MDX defects, and backfilling or repairing incomplete meetings, are fan-out workflows (one agent per meeting), run on demand and separate from this pipeline: see `workflows.md`. Why the pipeline itself stays a skill: `workflow-conversion-analysis.md`.
