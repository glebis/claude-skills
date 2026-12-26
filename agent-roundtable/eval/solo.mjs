#!/usr/bin/env node
// Runs every reviewer alone on every task and saves the raw replies.
//   [EVAL_SET=real] node solo.mjs [--tasks D1,S1] [--reviewers opus,kimi] [--reps 2] [--timeout 1200] [--gemini-reserve 5]
// Finished reviews are kept, so an interrupted run continues where it stopped.
import { execFile } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { parseArgs, promisify } from 'node:util';
import { HERE, createAgent, findings, pools, reviewers, tasks, workspace } from './common.mjs';
import { usage } from './usage.mjs';
import { openingPrompt, parseStatus } from '../scripts/prompts.mjs';

const { values: opt } = parseArgs({ options: {
  tasks: { type: 'string' }, reviewers: { type: 'string' }, reps: { type: 'string', default: '2' },
  timeout: { type: 'string', default: '1200' }, out: { type: 'string', default: join(HERE, 'results/solo') },
  'gemini-reserve': { type: 'string', default: '5' },
} });
const pick = (all, list) => {
  const ids = list ? list.split(',') : all;
  for (const id of ids) if (!all.includes(id)) throw new Error(`unknown id: ${id}`);
  return ids;
};
const taskIds = pick(tasks.map(t => t.id), opt.tasks);
const reviewerIds = pick(Object.keys(reviewers), opt.reviewers);

const brief = task => `Target: ${task.target}
Question: ${task.goal}
How to verify: ${task.verify}

Work only inside the current folder. Do not look at other copies or versions of this project elsewhere on this computer or online.
${task.type === 'real' ? 'What the author says about the change is in `_review/description.md`. Treat it as a claim to check, not as fact.\nPut the most important finding first; the rest in order of importance.\n' : ''}There may be several problems, one, or none. Report only problems you can support; saying that you found none is a valid result.
Start every finding on its own line, exactly like this: "### R-1 [blocker] Short title", with the severity blocker, major or minor. Then give the evidence and the fix.`;

// Tool calls that name an absolute path outside the copy, or this project's
// repository or installed skills. Such a review may have seen the answer.
function outside(lines, cwd) {
  return lines.filter(line => /claude-skills|\.claude\/skills|\bgit (log|show|clone|fetch)\b|web_?(search|fetch)|search_web|read_url|\b(curl|wget|gh) |https?:\/\//i.test(line.replaceAll(cwd, '')));
}
async function piToolCalls(sessionId) {
  if (!sessionId) return [];
  const { stdout } = await promisify(execFile)('find', [join(homedir(), '.pi/agent/sessions'), '-name', `*${sessionId}*`]).catch(() => ({ stdout: '' }));
  const file = stdout.trim().split('\n')[0];
  if (!file) return [];
  return readFileSync(file, 'utf8').split('\n').filter(Boolean).flatMap(line => {
    try { return (JSON.parse(line).message?.content ?? []).filter?.(p => p.type === 'toolCall').map(p => `${p.name} ${JSON.stringify(p.arguments)}`) ?? []; }
    catch { return []; }
  });
}

async function geminiLeft() {
  const { stdout } = await promisify(execFile)('agy', ['usage'], { timeout: 60_000 });
  const m = stdout.match(/^Gemini Models\s+Weekly Limit Remaining\s+(\d+)%/m);
  if (!m) throw new Error('cannot read the Gemini quota');
  return Number(m[1]);
}

// A subscription at its limit refuses every review, so its remaining ones wait for the next run.
const exhausted = new Set();

async function review(job) {
  const { task, reviewer, rep, path } = job;
  if (reviewers[reviewer].pool === 'gemini') {
    const left = await geminiLeft();
    if (left <= Number(opt['gemini-reserve'])) return console.log(`skip ${job.name}: Gemini weekly quota at ${left}%`);
  }
  const cwd = workspace(task);
  const log = [];
  const agent = createAgent(reviewer, cwd, line => log.push(line));
  const prompt = openingPrompt({ brief: brief(task), prefix: 'R', format: 'panel' });
  const record = { task: task.id, type: task.type, reviewer, rep, startedAt: new Date().toISOString() };
  const t0 = Date.now();
  try {
    await agent.start();
    Object.assign(record, { model: agent.model, effort: agent.effort, transport: agent.transport });
    const { text } = await agent.ask(prompt, Number(opt.timeout) * 1000);
    if (agent.transport === 'headless') log.push(...await piToolCalls(agent.nativeSessionId));
    Object.assign(record, { ok: Boolean(text.trim()), seconds: Math.round((Date.now() - t0) / 1000), findings: findings(text).map(({ body, ...f }) => f), status: parseStatus(text), outside: outside(log, cwd), log, text });
    if (!record.ok) record.error = 'empty reply';
  } catch (error) {
    Object.assign(record, { ok: false, seconds: Math.round((Date.now() - t0) / 1000), error: error.message, log, partial: error.partialText?.slice(-4000) });
  } finally { await agent.close(); }
  // Read after closing, when the CLI has written its session to disk.
  const { base, price } = reviewers[reviewer];
  record.cwd = cwd;
  try { record.usage = usage(base, cwd, t0, price); } catch (error) { record.usage = null; record.usageError = error.message; }
  if (/session (usage )?limit|usage limit|quota exceeded/i.test(record.error ?? '')) exhausted.add(reviewers[reviewer].pool);
  // A failure goes to its own file, so the next run tries that review again.
  writeFileSync(record.ok ? path : path.replace(/\.json$/, '.failed.json'), JSON.stringify(record, null, 2));
  console.log(`${record.ok ? 'done' : 'FAILED'} ${job.name} ${record.seconds}s ${record.ok ? `${record.findings.length} findings, status ${record.status.parsed ? 'ok' : record.status.error}${record.outside.length ? `, OUTSIDE ${record.outside.length}` : ''}, ${record.usage ? `$${record.usage.usd.toFixed(3)}` : 'cost unknown'}` : record.error}`);
}

mkdirSync(opt.out, { recursive: true });
const jobs = [];
for (let rep = 1; rep <= Number(opt.reps); rep++) for (const id of taskIds) for (const reviewer of reviewerIds) {
  const name = `${id}.${reviewer}.${rep}`;
  const path = join(opt.out, `${name}.json`);
  if (!existsSync(path)) jobs.push({ task: tasks.find(t => t.id === id), reviewer, rep, name, path });
}
console.log(`${jobs.length} reviews to run`);
await Promise.all(Object.entries(pools).flatMap(([pool, size]) => {
  const queue = jobs.filter(job => reviewers[job.reviewer].pool === pool);
  return Array.from({ length: size }, async () => { while (queue.length && !exhausted.has(pool)) await review(queue.shift()); });
}));
if (exhausted.size) console.log(`Limit reached: ${[...exhausted].join(', ')}. Run the same command again after it resets.`);
