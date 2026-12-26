// Shared by solo.mjs and grade.mjs.
import { execFileSync } from 'node:child_process';
import { cpSync, existsSync, mkdtempSync, readFileSync, realpathSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { AcpAgent } from '../scripts/acp-agent.mjs';
import { HeadlessAgent } from '../scripts/headless.mjs';

export const HERE = dirname(fileURLToPath(import.meta.url));
export const json = path => JSON.parse(readFileSync(path, 'utf8'));
// The ACP adapter for Claude is installed with the skill, not globally.
process.env.PATH = `${join(HERE, '../scripts/node_modules/.bin')}:${process.env.PATH}`;
// EVAL_SET=real uses the real bugs from public projects instead of the pilot tasks.
export const REAL = process.env.EVAL_SET === 'real';
export const { tasks } = json(join(HERE, REAL ? 'real-tasks.json' : 'tasks.json'));
export const { reviewers, pools } = json(join(HERE, 'reviewers.json'));
const registry = json(join(HERE, '../agents.json'));

export function config(id) {
  const r = reviewers[id];
  const cfg = structuredClone(registry[r.base]);
  if (r.model) cfg.model = r.model;
  if (r.extension) for (const key of ['start', 'resume']) {
    cfg.headless[key] = cfg.headless[key].map(arg => arg === '{skill}/scripts/pi-ollama.ts' ? join(HERE, r.extension) : arg);
  }
  return cfg;
}

// A fresh copy outside this repository for each review: reviewers cannot see the
// answer keys or the later fix by accident, and cannot affect each other.
export function workspace(task) {
  const dir = realpathSync(mkdtempSync(join(tmpdir(), 'review-')));
  if (task.type === 'real') {
    const src = join(HERE, 'results/repos', task.id);
    if (!existsSync(join(src, '_review/change.diff'))) throw new Error(`${task.id} is not downloaded: run node fetch-real.mjs ${task.id}`);
    cpSync(src, dir, { recursive: true });
    return dir;
  }
  if (task.git) {
    const root = execFileSync('git', ['-C', HERE, 'rev-parse', '--show-toplevel'], { encoding: 'utf8' }).trim();
    const tar = execFileSync('git', ['-C', root, 'archive', task.git, ...task.paths], { maxBuffer: 1 << 28 });
    execFileSync('tar', ['-x', '-C', dir], { input: tar });
    return join(dir, task.cd);
  }
  if (task.dir) cpSync(join(HERE, task.dir), dir, { recursive: true });
  else cpSync(join(HERE, task.file), join(dir, basename(task.file)));
  return dir;
}

export function createAgent(id, cwd, log) {
  const cfg = config(id);
  return new (cfg.transport === 'acp' ? AcpAgent : HeadlessAgent)(id, cfg, cwd, log);
}

// "### R-1 [blocker] Title" plus the text up to the next heading of that form.
export function findings(text) {
  const found = [...text.matchAll(/^#{2,4}\s*\**(R-\d+)\**\s*\[(blocker|major|minor)\]\s*(.+)$/gim)];
  return found.map((m, i) => ({ id: m[1].toUpperCase(), severity: m[2].toLowerCase(), title: m[3].trim(),
    body: text.slice(m.index + m[0].length, found[i + 1]?.index ?? text.length).split(/^#{1,2} |```roundtable-status/m)[0].trim() }));
}
