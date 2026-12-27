// Reads the tokens of a finished review from the session file its own CLI wrote.
// The review's folder name is unique, so it identifies the session.
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';

const files = (dir, ext) => existsSync(dir) ? readdirSync(dir, { recursive: true }).map(String).filter(f => f.endsWith(ext)).map(f => join(dir, f)) : [];
const lines = file => readFileSync(file, 'utf8').split('\n').filter(Boolean).flatMap(l => { try { return [JSON.parse(l)]; } catch { return []; } });
const matching = (root, name) => existsSync(root) ? readdirSync(root).filter(d => d.includes(name)).map(d => join(root, d)) : [];
const sum = calls => calls.reduce((t, c) => { for (const k of ['fresh', 'cached', 'written', 'output']) t[k] += c[k] ?? 0; t.calls++; return t; }, { fresh: 0, cached: 0, written: 0, output: 0, calls: 0 });

function claude(name) {
  const calls = new Map(); // one message spans several lines with the same usage
  for (const f of matching(join(homedir(), '.claude/projects'), name).flatMap(d => files(d, '.jsonl'))) for (const { message: m } of lines(f)) {
    if (m?.role === 'assistant' && m.usage) calls.set(m.id, { fresh: m.usage.input_tokens, cached: m.usage.cache_read_input_tokens, written: m.usage.cache_creation_input_tokens, output: m.usage.output_tokens });
  }
  return [...calls.values()];
}
const pi = name => matching(join(homedir(), '.pi/agent/sessions'), name).flatMap(d => files(d, '.jsonl')).flatMap(lines)
  .filter(l => l.message?.role === 'assistant' && l.message.usage).map(({ message: { usage: u } }) => ({ fresh: u.input, cached: u.cacheRead, written: u.cacheWrite, output: u.output }));

// Antigravity keeps protobuf without a published schema. Field 1.4 of each generation holds
// 2 = new input, 5 = cached input, 3 = output including thinking (checked: 9 + 10 = 3).
function fields(buf) {
  const out = {}; let i = 0;
  const varint = () => { let v = 0, s = 1; for (;;) { const c = buf[i++]; v += (c & 127) * s; s *= 128; if (c < 128) return v; } };
  while (i < buf.length) {
    const tag = varint(), type = tag & 7, id = Math.floor(tag / 8);
    if (type === 0) out[id] ??= varint();
    else if (type === 2) { const n = varint(); out[id] ??= buf.subarray(i, i + n); i += n; }
    else if (type === 1) i += 8; else if (type === 5) i += 4; else throw new Error('unknown field type');
  }
  return out;
}
function antigravity(name, since) {
  const dir = join(homedir(), '.gemini/antigravity-cli/conversations');
  for (const f of files(dir, '.db').filter(f => statSync(f).mtimeMs >= since)) {
    const db = new DatabaseSync(f, { readOnly: true });
    try {
      const meta = db.prepare('select data from trajectory_metadata_blob').get();
      if (!meta || !Buffer.from(meta.data).includes(name)) continue;
      return db.prepare('select data from gen_metadata order by idx').all().map(r => { const u = fields(fields(fields(Buffer.from(r.data))[1])[4]); return { fresh: u[2], cached: u[5], output: u[3] }; });
    } catch { /* a conversation in another format */ } finally { db.close(); }
  }
  return [];
}

// null when no session was found: an unknown cost must never count as zero.
export function usage(kind, cwd, since, price) {
  const name = basename(cwd).replace(/[^A-Za-z0-9-]/g, '-');
  const calls = kind === 'claude' ? claude(name) : kind === 'pi' ? pi(name) : antigravity(basename(cwd), since);
  if (!calls.length) return null;
  const t = sum(calls);
  return { ...t, usd: price && (t.fresh * price.fresh + t.cached * price.cached + t.written * (price.written ?? price.fresh) + t.output * price.output) / 1e6 };
}
