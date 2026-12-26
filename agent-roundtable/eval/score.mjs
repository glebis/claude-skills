#!/usr/bin/env node
// Scores every single reviewer, pair and trio from the saved solo reviews.
//   node score.mjs [--grader opus] [--miss 3] [--listed-only] [--caught-as major]
// Cost of a task = miss weight * missed blockers + false blockers, for the union of the reviews.
import { readdirSync } from 'node:fs';
import { join } from 'node:path';
import { parseArgs } from 'node:util';
import { HERE, json, reviewers, tasks } from './common.mjs';
import { collect } from './grade.mjs';

const { values: opt } = parseArgs({ options: { grader: { type: 'string', default: 'opus' }, miss: { type: 'string', default: '3' }, 'listed-only': { type: 'boolean', default: false }, 'caught-as': { type: 'string', default: 'minor' } } });
const rank = { none: 0, minor: 1, major: 2, blocker: 3 };

// reviews[task][reviewer] = one entry per run: { caught: blockers found, wrong: false blockers, seconds }
const reviews = {}, needed = {};
for (const task of tasks) {
  const issues = json(join(HERE, `results/grades/${task.id}.${opt.grader}.json`)).issues;
  const items = collect(task.id);
  // Listed problems keep the severity of the answer key; others get the grader's.
  const worth = i => !i.real && !i.key ? 'none' : i.key ? task.key.find(k => k.id === i.key).severity : i.severity;
  const name = i => i.key ?? i.issue;
  needed[task.id] = [...new Set([...task.key.filter(k => k.severity === 'blocker').map(k => k.id),
    ...(opt['listed-only'] ? [] : issues.filter(i => !i.key && worth(i) === 'blocker').map(name))])];
  reviews[task.id] = {};
  for (const file of readdirSync(join(HERE, 'results/solo')).filter(f => f.startsWith(`${task.id}.`) && !f.includes('failed')).sort()) {
    const run = { caught: new Set(), wrong: new Set(), seconds: json(join(HERE, 'results/solo', file)).seconds };
    for (const f of items.filter(i => i.review === file.replace('.json', ''))) {
      const mine = issues.filter(i => i.labels.includes(f.label));
      for (const i of mine) if (needed[task.id].includes(name(i)) && rank[f.severity] >= rank[opt['caught-as']]) run.caught.add(name(i));
      // A blocker is false when nothing it describes deserves more than minor.
      if (f.severity === 'blocker' && mine.every(i => rank[worth(i)] <= 1)) run.wrong.add(name(mine[0]));
    }
    (reviews[task.id][file.split('.')[1]] ??= []).push(run);
  }
}

function* multisets(ids, size, from = 0) {
  if (!size) { yield []; return; }
  for (let i = from; i < ids.length; i++) for (const rest of multisets(ids, size - 1, i)) yield [ids[i], ...rest];
}
// Every way to assign distinct runs to the members; the result is averaged over them.
function assignments(combo, task) {
  let sets = [[]];
  for (const id of combo) sets = sets.flatMap(set => (reviews[task][id] ?? []).filter(run => !set.includes(run)).map(run => [...set, run]));
  return sets;
}
function evaluate(combo, task) {
  const sets = assignments(combo, task);
  if (!sets.length) return null; // for example a reviewer twice when it ran once
  const each = sets.map(set => {
    const missed = needed[task].filter(n => !set.some(run => run.caught.has(n))).length;
    const wrong = new Set(set.flatMap(run => [...run.wrong])).size;
    return { missed, wrong, cost: Number(opt.miss) * missed + wrong, seconds: Math.max(...set.map(run => run.seconds)) };
  });
  return Object.fromEntries(['missed', 'wrong', 'cost', 'seconds'].map(k => [k, each.reduce((a, e) => a + e[k], 0) / each.length]));
}

const combos = [1, 2, 3].flatMap(size => [...multisets(Object.keys(reviewers), size)])
  .map(combo => ({ combo, by: Object.fromEntries(tasks.map(t => [t.id, evaluate(combo, t.id)])) }))
  .filter(c => tasks.every(t => c.by[t.id]));
const sum = (c, ids, k) => ids.reduce((a, id) => a + c.by[id][k], 0);
const table = (title, ids, limit) => {
  console.log(`\n${title}: ${ids.length} tasks, ${ids.reduce((a, id) => a + needed[id].length, 0)} blockers to find`);
  console.log('cost   missed  false  slowest(s)  reviewers');
  [...combos].sort((a, b) => sum(a, ids, 'cost') - sum(b, ids, 'cost') || a.combo.length - b.combo.length).filter((c, i) => i < limit || c.combo.length === 1 || c.combo.join() === 'opus,opus')
    .forEach(c => console.log([sum(c, ids, 'cost').toFixed(1).padEnd(6), sum(c, ids, 'missed').toFixed(1).padEnd(7), sum(c, ids, 'wrong').toFixed(1).padEnd(6), String(Math.round(sum(c, ids, 'seconds') / ids.length)).padEnd(11), c.combo.join(' + ')].join(' ')));
};
const all = tasks.map(t => t.id);
table('ALL', all, 10);
for (const type of ['diff', 'feature', 'spec', 'control']) table(type.toUpperCase(), tasks.filter(t => t.type === type).map(t => t.id), 5);

// How stable is the winner? Redraw the tasks within each type and count who comes first.
const wins = {}, draws = 4000;
const types = Object.values(Object.groupBy(tasks, t => t.type)).map(ts => ts.map(t => t.id));
for (let n = 0; n < draws; n++) {
  const ids = types.flatMap(ts => ts.map(() => ts[Math.floor(Math.random() * ts.length)]));
  const costs = combos.map(c => sum(c, ids, 'cost')), best = Math.min(...costs);
  const first = combos.filter((c, i) => costs[i] - best < 1e-9);
  for (const c of first) wins[c.combo.join(' + ')] = (wins[c.combo.join(' + ')] ?? 0) + 1 / first.length;
}
console.log('\nShare of redraws in which a combination comes first:');
Object.entries(wins).sort((a, b) => b[1] - a[1]).slice(0, 8).forEach(([c, w]) => console.log(`${(100 * w / draws).toFixed(0).padStart(3)}%  ${c}`));
