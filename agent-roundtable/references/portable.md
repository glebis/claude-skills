# Portable roundtable for Astra without a local runner

Use this when local execution is unavailable. It preserves the review method, not ACP, CLI session recovery, or runner telemetry.

1. Give each independent reviewer the same short brief: target, goal, scope, verification, relevant evidence and constraints. Use only reviewers and data the user has authorized. Start with blinded reviews; don't tell reviewers the moderator's conclusion.
2. Collect each response separately: attributable findings with stable IDs, evidence, recommended change, and whether it blocks. If Astra cannot dispatch, hand the user copyable individual review requests and wait for the real replies. No replies means **brief prepared**, not **panel run**.
3. For each disagreement send only the relevant competing positions, using stable IDs. Ask each reviewer what evidence would change their mind and whether the issue still blocks. Have up to two follow-up rounds by default; stop sooner when they agree or further work needs new evidence.
4. Draft a prioritized result using [the output template](output-template.md). Ask each original reviewer to approve or object, with a specific change for each objection. Label missing votes and open disagreements. The moderator doesn't vote; role-play is not an independent review.
5. Report who actually reviewed, how replies were collected, how many rounds happened, and the vote outcomes. Say **not run**, **partial review**, or **no consensus** where appropriate. Don't imply parity with runner safeguards or fabricate timing, model identities, or state files.

**Smoke example:** ask two reviewers to assess a fictional export rule: “CSV export preserves the selected row order. Empty selection produces a header-only file.” If one reviewer objects that zero selected rows should instead cancel export, keep this under open disagreements unless real reviewer replies settle it. No provider or private checkout is needed to exercise the local runner with its test fixture.
