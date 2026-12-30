# Personal repository publishing standard

Keep project-specific content first. The reader needs to know what it does, who
it is for, how to try it, whether it is stable, and the limitations before
encountering general promotion.

## README structure

- Name, one-line purpose, maturity/version and real product or example links.
- A quiet personal byline near the introduction, using the current author profile:
  `By [{{author}}]({{url}}) · [Work with me]({{consulting_url}}) · [Buy me a coffee]({{coffee_url}})`.
  Preserve an existing more useful support/consulting section or collaboration
  credit. Do not invent endorsements, authorship, prices, or contact details.
- Related product family links near the introduction where applicable (for example
  CONFIDE Desktop, benchmark, scanner and toolkit). Link siblings reciprocally.
- Quick start and copyable installation instructions for a human **and an agent**.
  Specify prerequisites, exact installer/tag, data downloads, checksums and smoke
  test when applicable. Distinguish an installed/released capability from a demo.
- Real outputs, examples/screenshots and evidence; link reproducible synthetic
  evals if applicable. Say what has not been tested or cannot be claimed.
- Usage, contributing/security, license and separate third-party/data notices.
- A compact Related projects or More from the author section selected from the
  current author profile and live public GitHub repositories. Choose 2–4 relevant
  siblings, never self-links or a stale blanket list. Respect other contributors
  and opt-outs. No placeholder badges or unnecessary repetition.

## GitHub update and release gate

1. Read the actual default branch README (not just a local copy), repo visibility,
   current releases, links and contribution conventions. Do not publish private
   data or modify forks, archives, other owners' repositories, unrelated files,
   licenses, tags or binaries just to add personal links.
2. Update the README for the release's real features, version, tested platforms,
   installation, agent setup and links. Review the exact diff, preserve existing
   authored content and test scope. Do not rewrite an old immutable release.
3. Commit README and relevant release docs as scoped changes, using the project's
   PR/default-branch workflow and current blob/branch SHA; never force push. If
   changing docs affects a deterministic build, keep the already released tag
   and checksums intact and explicitly distinguish the default branch.
4. Verify the live public README, links and released assets against the intended
   version. Do not treat a local commit, hypothetical release, or unavailable CI
   as a shipped release. Report the verified links and any remaining blockers.
5. Refresh the owner's profile README `Recently active projects` section after
   a public release or meaningful update. Show roughly 10–12 **unique projects**
   ordered by latest substantive default-branch commit or release publication.
   Omit forks, archives, private projects, drafts, recurring content jobs and
   promotional README/funding-only changes. Link the repository, with its recent
   release as a secondary link where relevant; group companion assets such as
   evaluation kits under the same project. Never show a release log with repeated
   project names. The helper `scripts/recent_projects.py --owner OWNER` previews
   the marked block, preserving existing project titles/descriptions; add
   `--apply` only with authorization for the profile update. Leave other sections
   untouched. Keep teaching and programs linked to the author's current site.

For README-only refreshes, do steps 1–4 without version bumps, rebuilding binaries,
or creating a release. Record evidence of the update and the resulting commit.
