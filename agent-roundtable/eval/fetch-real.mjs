#!/usr/bin/env node
// Downloads the source of the real-bug tasks: only the listed folders, at the commit that
// introduced the bug, without git history. Copies are kept in results/repos (ignored by git).
//   node fetch-real.mjs [R01,R02]
import { execFile } from 'node:child_process';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { promisify } from 'node:util';
import { HERE, json } from './common.mjs';

const run = promisify(execFile);
const only = process.argv[2]?.split(',');
const queue = json(join(HERE, 'real-tasks.json')).tasks.filter(t => !only || only.includes(t.id));

async function fetchTask(task) {
  const src = join(HERE, 'results/repos', task.id), done = join(src, '_review/change.diff');
  if (existsSync(done)) return;
  // The history lives outside the copy that reviewers get.
  const gitDir = join(HERE, 'results/git', task.repo.replace('/', '__'));
  mkdirSync(src, { recursive: true });
  const git = (...args) => run('git', [`--git-dir=${gitDir}`, `--work-tree=${src}`, ...args], { maxBuffer: 1 << 28, timeout: 300_000, env: { ...process.env, GIT_TERMINAL_PROMPT: '0', GIT_LFS_SKIP_SMUDGE: '1', GIT_INDEX_FILE: join(gitDir, `index-${task.id}`) } });
  await run('git', ['init', '-q', '--bare', gitDir]);
  await git('config', 'core.bare', 'false');
  await git('config', 'remote.origin.url', `https://github.com/${task.repo}.git`);
  await git('config', 'remote.origin.promisor', 'true');
  await git('config', 'remote.origin.partialclonefilter', 'blob:none');
  await git('fetch', '-q', '--depth=1', '--filter=blob:none', 'origin', task.commit, task.parent);
  await git('--glob-pathspecs', 'checkout', '-q', '-f', task.commit, '--', ...task.paths.map(p => p.includes('*') || /\.\w+$/.test(p) ? p : `${p}/**`));
  const { stdout } = await git('diff', '--no-ext-diff', task.parent, task.commit);
  mkdirSync(join(src, '_review'), { recursive: true });
  writeFileSync(join(src, '_review/description.md'), `# ${task.title}\n\n${task.description}\n`);
  writeFileSync(done, stdout); // last: marks the copy as complete
  console.log(`${task.id} ${task.repo} ${(await run('du', ['-sh', src])).stdout.split('\t')[0].trim()}, diff ${Math.round(stdout.length / 1024)}k`);
}
let failed = 0;
// One download per repository at a time, because tasks of a repository share its git folder.
const groups = Object.values(Object.groupBy(queue, t => t.repo));
await Promise.all(Array.from({ length: 6 }, async () => {
  while (groups.length) for (const t of groups.shift()) await fetchTask(t).catch(e => { failed++; console.log(`FAILED ${t.id} ${t.repo}: ${(e.stderr || e.message).slice(-300)}`); });
}));
process.exitCode = failed ? 1 : 0;
