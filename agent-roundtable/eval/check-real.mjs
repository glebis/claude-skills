#!/usr/bin/env node
// Checks the downloaded real-bug tasks: the introducing change is applied, the later fix is
// not, and nothing in the folder names the fix or gives instructions to AI tools.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { HERE, json } from './common.mjs';

const isTest = f => /test|spec|\.md$|\.changeset|docs\/|CHANGE|\.ya?ml$|\.snap|\.txt$|golden/i.test(f);
function hunks(diff, sign) {
  const out = {}; let file, inHunk = false;
  for (const l of diff.split('\n')) {
    if (l.startsWith('diff --git')) { file = l.split(' b/').pop(); inHunk = false; }
    else if (l.startsWith('@@')) inHunk = true;
    else if (inHunk && l[0] === sign && l.trim().length > 14) (out[file] ??= []).push(l.slice(1).trim());
  }
  return out;
}
let bad = 0;
const { tasks } = json(join(HERE, 'real-tasks.json'));
const mined = Object.fromEntries(json(join(HERE, 'results/mining/good.json')).map(g => [`${g.repo}#${g.fix}`, g.i]));
for (const t of tasks) {
  const src = join(HERE, 'results/repos', t.id), problems = [];
  const text = f => existsSync(join(src, f)) ? readFileSync(join(src, f), 'utf8') : null;
  const cause = hunks(text('_review/change.diff'), '+');
  let seen = 0, total = 0;
  for (const [f, ls] of Object.entries(cause)) { const s = text(f); if (s === null) { if (!isTest(f)) problems.push(`not downloaded: ${f}`); continue; } for (const l of ls) { total++; seen += s.includes(l); } }
  if (seen < total) problems.push(`${total - seen}/${total} added lines absent`);
  const fix = hunks(readFileSync(join(HERE, `results/mining/d/${mined[`${t.repo}#${t.fix.pr}`]}.fixd.diff`), 'utf8'), '+');
  let fixed = 0, fixTotal = 0;
  for (const [f, ls] of Object.entries(fix)) { if (isTest(f)) continue; const s = text(f); if (s === null) { problems.push(`file of the fix missing: ${f}`); continue; } for (const l of ls) { fixTotal++; fixed += s.includes(l); } }
  // Short generic lines of a fix often exist elsewhere in the file, so only a full match counts.
  if (fixTotal > 1 && fixed === fixTotal) problems.push(`fix present? ${fixed}/${fixTotal}`);
  const all = readdirSync(src, { recursive: true }).map(String);
  const steer = all.filter(f => /(^|\/)(CLAUDE|AGENTS|GEMINI)[^/]*\.md$|(^|\/)\.(claude|cursor|gemini|agents)(\/|$)|(^|\/)\.git$/i.test(f));
  if (steer.length) problems.push(`instructions or history: ${steer}`);
  let hit = ''; try { hit = execFileSync('grep', ['-rnE', `#${t.fix.pr}\\b|${t.fix.commit.slice(0, 9)}`, src], { encoding: 'utf8' }); } catch {}
  if (hit) problems.push(`names the fix: ${hit.slice(0, 150)}`);
  if (problems.length) bad++;
  console.log(`${t.id} added lines ${seen}/${total}, fix lines ${fixed}/${fixTotal}${problems.length ? `  !! ${problems.join('; ')}` : ''}`);
}
console.log(`${tasks.length - bad}/${tasks.length} clean`);
