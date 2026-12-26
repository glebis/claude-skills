import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';
const mode = process.argv[2];
if (mode === 'ignore-term') process.on('SIGTERM', () => {});
const send = value => process.stdout.write(`${JSON.stringify(value)}\n`);
const chunk = text => send({ jsonrpc: '2.0', method: 'session/update', params: { sessionId: 'fake', update: { sessionUpdate: 'agent_message_chunk', content: { type: 'text', text } } } });
let selectedModel = 'fast';
const configOptions = () => [{ id: 'model', name: 'Model', category: 'model', type: 'select', currentValue: selectedModel,
  options: [{ group: 'provider', name: 'Provider', options: [{ value: 'fast', name: 'Fast' }, { value: 'deep', name: 'Deep', description: 'More capable' }] }] }];
// pins*: behaves like Claude Code, which starts in the user's own mode and effort.
const pins = { mode: 'auto', effort: 'low' };
const pinOptions = () => [...configOptions(),
  { id: 'effort', name: 'Effort', category: 'thought_level', type: 'select', currentValue: pins.effort, options: ['low', 'high'].map(value => ({ value, name: value })) },
  { id: 'mode', name: 'Mode', category: 'mode', type: 'select', currentValue: pins.mode, options: ['default', 'auto'].map(value => ({ value, name: value })) }];
const update = value => send({ jsonrpc: '2.0', method: 'session/update', params: { sessionId: 'fake', update: value } });
const say = (messageId, text) => update({ sessionUpdate: 'agent_message_chunk', ...(messageId ? { messageId } : {}), content: { type: 'text', text } });
const STATUS = '```roundtable-status\n{"stance":"converged","blocking":[],"new_issues":[],"resolved":[]}\n```';
let onPermission;
let pending;
createInterface({ input: process.stdin }).on('line', line => {
  const message = JSON.parse(line);
  if (message.id === 'permission' && !message.method) return onPermission(message.result);
  const reply = result => send({ jsonrpc: '2.0', id: message.id, result });
  if (message.method === 'initialize') reply({ protocolVersion: 1, agentCapabilities: {}, agentInfo: { name: 'fake', version: '1' } });
  if (message.method === 'session/new') reply({ sessionId: 'fake', ...(mode.startsWith('models') ? { configOptions: configOptions() } : mode.startsWith('pins') ? { configOptions: pinOptions() } : {}) });
  if (message.method === 'session/set_config_option') {
    if (mode === 'models-hang') return;
    if (mode.startsWith('pins')) {
      const { configId, value } = message.params;
      if (configId === 'model') { selectedModel = value; pins.effort = 'low'; } // a model switch resets effort
      else if (mode !== 'pins-stuck') pins[configId] = value;
      return reply({ configOptions: pinOptions() });
    }
    if (mode !== 'models-mismatch') selectedModel = message.params.value;
    reply({ configOptions: configOptions() });
  }
  if (message.method === 'session/prompt') {
    if (mode === 'pins-env') { chunk(process.env.FAKE_MODEL ?? 'unset'); return reply({ stopReason: 'end_turn' }); }
    if (mode.startsWith('pins')) {
      const finish = result => { chunk(JSON.stringify({ ...pins, model: selectedModel, result })); reply({ stopReason: 'end_turn' }); };
      if (pins.mode === 'auto') return finish('wrote without asking');
      onPermission = result => finish(result.outcome.optionId);
      return send({ jsonrpc: '2.0', id: 'permission', method: 'session/request_permission', params: { sessionId: 'fake',
        toolCall: { toolCallId: 't1', kind: 'edit', title: 'Write', locations: [{ path: process.cwd() + '/new.txt' }] },
        options: [{ optionId: 'yes', name: 'Yes', kind: 'allow_once' }, { optionId: 'no', name: 'No', kind: 'reject_once' }] } });
    }
    if (mode === 'split-tool') { say(null, 'Check'); say(null, 'ing.'); update({ sessionUpdate: 'tool_call', toolCallId: 't1', kind: 'read', title: 'Read' }); say(null, STATUS); return reply({ stopReason: 'end_turn' }); }
    if (mode === 'split-id') { say('m1', 'Check'); say('m1', 'ing.'); say('m2', STATUS.slice(0, 9)); say('m2', STATUS.slice(9)); return reply({ stopReason: 'end_turn' }); }
    if (mode === 'crash') return process.exit(23);
    if (mode === 'eof') return process.stdout.end();
    if (mode === 'hang' || mode === 'ignore-term' || mode === 'cancel') { pending = reply; return; }
    if (mode === 'late') { pending = reply; setTimeout(() => { chunk('LATE'); reply({ stopReason: 'end_turn' }); }, 120); return; }
    if (mode === 'error') return send({ jsonrpc: '2.0', id: message.id, error: { code: -32603, message: 'credentials expired' } });
    if (mode === 'descendant') {
      const child = spawn(process.execPath, ['-e', "process.on('SIGTERM', () => {}); setInterval(() => {}, 1000)"], { stdio: 'ignore' });
      setTimeout(() => { chunk(String(child.pid)); reply({ stopReason: 'end_turn' }); }, 80); return;
    }
    if (mode === 'models-update') { selectedModel = 'deep'; send({ jsonrpc: '2.0', method: 'session/update', params: { sessionId: 'fake', update: { sessionUpdate: 'config_option_update', configOptions: configOptions() } } }); }
    if (mode.startsWith('models')) { chunk(selectedModel); reply({ stopReason: 'end_turn' }); return; }
    chunk(mode === 'audit' ? 'Audit\n```roundtable-status\n{"stance":"converged","blocking":[],"new_issues":[],"resolved":[]}\n```' : 'CLEAN'); reply({ stopReason: 'end_turn' });
  }
  if (message.method === 'session/cancel' && mode === 'cancel') pending?.({ stopReason: 'cancelled' });
});
