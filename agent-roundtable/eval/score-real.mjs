#!/usr/bin/env node
// Compares approaches on the real bugs: bugs found, false blockers, tokens, list price, time.
//   node score-real.mjs [--graders opus,neon,kimi] [--top 5] [--round 1]
// A bug counts as found when most graders match one of the first --top findings to it.
// "serious": found and rated blocker or major, so an author would act on it.
// Each approach is compared with the best cheaper one; ranges come from redrawing the tasks.
process.env.EVAL_SET = 'real';
const { existsSync, readdirSync } = await import('node:fs');
const { join } = await import('node:path');
const { parseArgs } = await import('node:util');
const { HERE, json, reviewers, tasks } = await import('./common.mjs');
const { collect } = await import('./grade.mjs');

const { values: opt } = parseArgs({ options: { graders: { type: 'string', default: 'opus,neon,kimi' }, top: { type: 'string', default: '5' }, round: { type: 'string' } } });
const graders = opt.graders.split(','), top = Number(opt.top);
const majority = votes => votes.filter(Boolean).length * 2 > votes.length;
const mean = xs => xs.reduce((a, x) => a + x, 0) / xs.length;

const runs = {}; // runs[task][reviewer] = [{ found, wrong, usd, tokens, seconds }]
let split = 0, judged = 0;
for (const task of tasks.filter(t => !opt.round || String(t.round) === opt.round)) {
  const grades = graders.map(g => join(HERE, `results/grades/${task.id}.${g}.json`)).filter(existsSync).map(p => json(p).issues);
  if (grades.length < graders.length) continue; // every task is judged by the full panel
  // collect() shuffles for the graders; the reviewer's own order decides what is in the top.
  const byReview = Object.groupBy(collect(task.id).sort((a, b) => a.order - b.order), f => f.review);
  runs[task.id] = {};
  for (const file of readdirSync(join(HERE, 'results/solo')).filter(f => f.startsWith(`${task.id}.`) && !f.includes('failed')).sort()) {
    const record = json(join(HERE, 'results/solo', file)), mine = byReview[file.replace('.json', '')] ?? [];
    const about = (issues, f) => issues.filter(i => i.labels.includes(f.label));
    const match = mine.slice(0, top).map(f => grades.map(g => about(g, f).some(i => i.key)));
    for (const v of match) { judged++; if (new Set(v).size > 1) split++; }
    const wrong = mine.filter(f => f.severity === 'blocker' && majority(grades.map(g => about(g, f).every(i => !i.key && ['none', 'minor'].includes(i.real ? i.severity : 'none')))));
    const u = record.usage;
    (runs[task.id][file.split('.')[1]] ??= []).push({ found: match.some(majority), serious: match.some((v, i) => majority(v) && ['blocker', 'major'].includes(mine[i].severity)), wrong: wrong.length, seconds: record.seconds, usd: u?.usd ?? NaN, tokens: u ? u.fresh + u.cached + u.written + u.output : NaN });
  }
}
const ids = Object.keys(runs), names = Object.keys(reviewers);
if (!ids.length) { console.log(`No task has grades from all of: ${graders}`); process.exit(1); }

const approaches = names.flatMap((a, i) => [[a], ...names.slice(i).map(b => [a, b])]);
function evaluate(combo, id) {
  let sets = [[]];
  for (const r of combo) sets = sets.flatMap(s => (runs[id][r] ?? []).filter(x => !s.includes(x)).map(x => [...s, x]));
  if (!sets.length) return null;
  const avg = f => mean(sets.map(f)), total = k => s => s.reduce((a, x) => a + x[k], 0);
  return { found: avg(s => Number(s.some(x => x.found))), serious: avg(s => Number(s.some(x => x.serious))), wrong: avg(total('wrong')), usd: avg(total('usd')), tokens: avg(total('tokens')), seconds: avg(s => Math.max(...s.map(x => x.seconds))) };
}
const rows = approaches.map(combo => ({ name: combo.join(' + '), by: ids.map(id => evaluate(combo, id)) })).filter(r => r.by.every(Boolean))
  .map(r => ({ ...r, ...Object.fromEntries(['found', 'serious', 'wrong', 'usd', 'tokens', 'seconds'].map(k => [k, mean(r.by.map(b => b[k]))])) })).sort((a, b) => a.usd - b.usd);

// Paired: both approaches are always redrawn on the same tasks.
function gain(row, base) {
  const d = row.by.map((b, i) => b.found - base.by[i].found), draws = Array.from({ length: 4000 }, () => mean(d.map(() => d[Math.floor(Math.random() * d.length)]))).sort((a, b) => a - b);
  return { mean: mean(d), low: draws[100], high: draws[3899] };
}
const pct = x => `${Math.round(100 * x)}%`;
console.log(`${ids.length} tasks, bug among the first ${top} findings, graders: ${graders.join(', ')} (disagreed on ${split} of ${judged} findings)\n`);
console.log('found  serious  false/task  $/task   ktok/task  seconds  approach                 against the best cheaper approach');
rows.forEach((r, i) => {
  const base = rows.slice(0, i).reduce((a, b) => !a || b.found > a.found ? b : a, null), g = base && gain(r, base);
  const verdict = !g ? '' : `${g.mean >= 0 ? '+' : ''}${pct(g.mean)} (${pct(g.low)} to ${pct(g.high)}) vs ${base.name}${g.low > 0 ? ' BETTER' : g.high < 0 ? ' WORSE' : ' unclear: take the cheaper'}`;
  console.log([pct(r.found).padEnd(6), pct(r.serious).padEnd(8), r.wrong.toFixed(2).padEnd(11), r.usd.toFixed(3).padEnd(8), String(Math.round(r.tokens / 1000)).padEnd(10), String(Math.round(r.seconds)).padEnd(8), r.name.padEnd(24), verdict].join(' '));
});
