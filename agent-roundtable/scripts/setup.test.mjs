import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, readFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setup, loadModelConfig, withModelConfig, parseModelSelections, configPath, aliasWarning } from './setup.mjs';
import { AcpAgent } from './acp-agent.mjs';
const temp = () => mkdtempSync(join(tmpdir(), 'roundtable-setup-test-'));
const catalog = { supported: true, configId: 'model', currentModel: 'fast', models: [{ id: 'fast', name: 'Fast' }, { id: 'deep', name: 'Deep' }] };
function fake(registry = { a: {}, b: {} }) {
  const agents = [];
  return { agents, deps: { registry, createAgent(id) {
    const record = { id, closed: false, prompts: 0 }; agents.push(record);
    return { async start() {}, getModelCatalog: () => catalog, async ask() { record.prompts++; throw new Error('setup must not prompt'); }, async close() { record.closed = true; } };
  } } };
}
test('setup discovers without inference or modifying files', async () => {
  const cwd = temp(), f = fake();
  const report = await setup({ ids: ['a', 'b'], cwd }, f.deps);
  assert.equal(report.saved, false); assert.equal(existsSync(configPath(cwd)), false);
  assert.deepEqual(report.agents.a.models, catalog.models);
  assert.ok(f.agents.every(a => a.closed && a.prompts === 0));
});
test('selections persist atomically, retain other agents, and @default clears override', async () => {
  const cwd = temp(), f = fake();
  await setup({ ids: ['a', 'b'], cwd, selections: { a: 'deep', b: 'fast' } }, f.deps);
  assert.deepEqual(loadModelConfig(cwd).agents.a, { model: 'deep', modelConfigId: 'model' });
  await setup({ ids: ['a'], cwd, selections: parseModelSelections('a=@default') }, f.deps);
  const config = loadModelConfig(cwd);
  assert.equal(config.agents.a.model, null); assert.equal(config.agents.b.model, 'fast');
  const registry = withModelConfig({ a: { acp: ['fake'] }, b: {} }, config);
  assert.equal(registry.a.model, undefined); assert.equal(registry.b.model, 'fast');
});
test('invalid selections do not partially overwrite saved configuration', async () => {
  const cwd = temp(), f = fake();
  await setup({ ids: ['a'], cwd, selections: { a: 'fast' } }, f.deps);
  const before = readFileSync(configPath(cwd), 'utf8');
  await assert.rejects(setup({ ids: ['a', 'b'], cwd, selections: { a: 'deep', b: 'not-advertised' } }, f.deps), /not advertised/);
  assert.equal(readFileSync(configPath(cwd), 'utf8'), before);
});
test('custom config starts independently and read failures are explicit', async () => {
  const cwd = temp(), f = fake();
  await setup({ ids: ['a'], cwd, selections: { a: 'deep' } }, f.deps);
  const report = await setup({ ids: ['b'], cwd, path: 'other.json', selections: { b: 'fast' } }, f.deps);
  assert.deepEqual(Object.keys(report.configuration.agents), ['b']);
  assert.throws(() => loadModelConfig(cwd, 'missing.json'), /does not exist/);
  writeFileSync(join(cwd, 'broken.json'), '{');
  assert.throws(() => loadModelConfig(cwd, 'broken.json'));
});
test('interactive selection uses injected chooser and rejects unsupported catalogs', async () => {
  const cwd = temp(), f = fake();
  const report = await setup({ ids: ['a'], cwd, interactive: true }, { ...f.deps, choose: async (id, options) => {
    assert.equal(id, 'a'); assert.equal(options.currentModel, 'fast'); return 'deep';
  } });
  assert.equal(report.saved, true); assert.equal(report.configuration.agents.a.model, 'deep');
  await assert.rejects(setup({ ids: ['a'], cwd, selections: { a: 'deep' } }, { registry: { a: {} }, createAgent: () => ({ async start() {}, getModelCatalog: () => ({ supported: false, models: [] }), async close() {} }) }), /not advertised/);
});
test('real SDK setup discovers grouped models and closes without prompting', async () => {
  const cwd = temp(), owned = [];
  const fixture = fileURLToPath(new URL('./fixtures/fake-acp.mjs', import.meta.url));
  const report = await setup({ ids: ['a'], cwd, selections: { a: 'deep' } }, { registry: { a: {} }, createAgent(id) {
    const agent = new AcpAgent(id, { acp: [process.execPath, fixture, 'models'] }, cwd, () => {}, { initializeMs: 1000, closeGraceMs: 30 });
    agent.ask = () => { throw new Error('setup must not send a prompt'); };
    owned.push(agent); return agent;
  } });
  assert.equal(report.saved, true); assert.equal(report.agents.a.currentModel, 'fast');
  assert.equal(report.configuration.agents.a.model, 'deep');
  for (const agent of owned) assert.throws(() => process.kill(agent.proc.pid, 0), { code: 'ESRCH' });
});
test('discovery errors close agents, cannot silently save a model, and abort never writes', async () => {
  const cwd = temp(); let closed = 0;
  const deps = { registry: { a: {} }, createAgent: () => ({ async start() { throw new Error('auth unavailable'); }, async close() { closed++; } }) };
  const report = await setup({ ids: ['a'], cwd }, deps);
  assert.match(report.agents.a.error, /auth unavailable/); assert.equal(closed, 1);
  await assert.rejects(setup({ ids: ['a'], cwd, selections: { a: 'deep' } }, deps), /configuration unchanged/);
  const signal = AbortSignal.abort(new Error('cancel setup'));
  await assert.rejects(setup({ ids: ['a'], cwd, selections: { a: 'deep' }, signal }, deps), /cancel setup/);
  assert.equal(existsSync(configPath(cwd)), false);
});
test('selection parser and config reject duplicates, unknown agents and invalid schemas', () => {
  assert.deepEqual(parseModelSelections('a=provider/model,b=default'), { a: 'provider/model', b: 'default' });
  assert.throws(() => parseModelSelections('a=deep,a=fast'), /Use --models/);
  assert.throws(() => withModelConfig({}, { agents: { missing: { model: 'deep' } } }), /unknown agent/);
  const cwd = temp(); writeFileSync(configPath(cwd), JSON.stringify({ version: 2, agents: {} }));
  assert.throws(() => loadModelConfig(cwd), /Invalid model configuration/);
});

test('registry pins survive a cleared model choice, config can override effort, and bad effort is rejected', () => {
  const registry = { a: { model: 'exact-1', effort: 'high' } };
  const merged = agent => withModelConfig(registry, { agents: { a: agent } }).a;
  assert.equal(merged({ model: null }).model, 'exact-1'); assert.equal(merged({ model: null }).effort, 'high');
  assert.equal(merged({ model: 'exact-2', effort: 'max' }).model, 'exact-2'); assert.equal(merged({ effort: 'max' }).effort, 'max');
  const cwd = temp(); writeFileSync(configPath(cwd), JSON.stringify({ version: 1, agents: { a: { effort: 'extreme' } } }));
  assert.throws(() => loadModelConfig(cwd), /Invalid model or effort/);
});
test('choosing a model keeps a saved effort and warns about an alias', async () => {
  const cwd = temp(), f = fake({ a: { modelAliases: ['deep'] } });
  writeFileSync(configPath(cwd), JSON.stringify({ version: 1, agents: { a: { effort: 'max' } } }));
  const report = await setup({ ids: ['a'], cwd, selections: { a: 'deep' } }, f.deps);
  assert.deepEqual(loadModelConfig(cwd).agents.a, { model: 'deep', modelConfigId: 'model', effort: 'max' });
  assert.match(report.warnings[0], /alias/);
});
test('the shipped registry pins Claude to an exact model, high effort and an asking mode', () => {
  const { claude } = JSON.parse(readFileSync(new URL('../agents.json', import.meta.url), 'utf8'));
  assert.equal(claude.model, 'claude-opus-5-6'); assert.equal(claude.effort, 'high'); assert.equal(claude.mode, 'default');
  assert.equal(aliasWarning('claude', claude), null);
  for (const model of ['opus', 'opus[1m]', 'default']) assert.match(aliasWarning('claude', { ...claude, model }), /exact model ID/);
});

test('the shipped registry keeps pi to read-only tools and pins Antigravity to Helium in an asking mode', () => {
  const { pi, antigravity } = JSON.parse(readFileSync(new URL('../agents.json', import.meta.url), 'utf8'));
  for (const argv of [pi.headless.start, pi.headless.resume]) {
    assert.equal(argv[argv.indexOf('--tools') + 1], 'read,grep,find,ls');
    assert.ok(['--no-extensions', '--no-mcp'].every(flag => argv.includes(flag)));
  }
  const extension = readFileSync(new URL('./pi-ollama.ts', import.meta.url), 'utf8');
  const [provider, id] = pi.model.split('/');
  assert.ok(extension.includes(`registerProvider("${provider}"`) && extension.includes(`id: "${id}"`), 'agents.json and pi-ollama.ts must name the same model');
  assert.match(extension, /reasoning: true/);
  assert.equal(antigravity.model, 'gemini-helium'); assert.equal(antigravity.mode, 'default');
});
