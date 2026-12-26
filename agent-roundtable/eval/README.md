# Which reviewers, in which combination?

Two task sets, one runner. The pilot set (`tasks.json`, 12 tasks from this repository) proved too easy to rank reviewers. The real set (`real-tasks.json`) has 30 merged changes from public projects; each introduced a bug that was fixed after 1 November 2026, and the fix names the change.

```bash
node fetch-real.mjs                       # download the sources, about 5 minutes, 100 MB
node check-real.mjs                       # change applied, fix absent, no hints (needs results/mining)
EVAL_SET=real node solo.mjs --reviewers opus,deepseek --tasks R01,R04,R07,R10,R13,R16,R19,R22,R25,R28
EVAL_SET=real node grade.mjs --graders opus,neon,kimi
node score-real.mjs --round 1
```

- **Found:** most graders match one of the reviewer's first five findings to the known bug.
- **Serious:** the same, and the reviewer rated the bug blocker or major. A bug listed as minor is easily ignored.
- **Cost:** tokens come from the session files of each CLI, prices from `reviewers.json`. An unknown cost is `null`, never zero.
- **Choice:** an approach must beat the best cheaper one; if the range includes zero, take the cheaper one.
- **Two rounds:** `round: 1` marks 10 tasks for every approach. Only the better half continues to the other 20.
- Runs resume: finished reviews are kept, and a subscription that hits its limit stops until the next run.

Limits: reviewers see only the folders around the change, so full projects cannot be built. Opus has a shell and runs extracted pieces of code; the pi reviewers (DeepSeek, Kimi) can only read and search. The comparison is of model plus tools, not of models alone. The key lists one known bug per task, so other real bugs count as neither found nor false. Merging two reviews is not in the cost of a pair.

All keys were written from the fix and checked against the source by reading, not by running the code.
