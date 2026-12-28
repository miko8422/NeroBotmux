import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { ManagerHost, normalizeLarkEvent } from '../src/foundation/index.ts';

class FakeAdapter {
  calls = [];
  async start() { this.calls.push('start'); return { backendSessionId: 'backend-1' }; }
  async observe(id) { this.calls.push(`observe:${id}`); return { sessionId: id, status: 'running', turn: 'working' }; }
  async inject(id, payload) { this.calls.push(`inject:${id}:${payload}`); }
  async interrupt(id) { this.calls.push(`interrupt:${id}`); }
  async close(id) { this.calls.push(`close:${id}`); }
}

const adapter = new FakeAdapter();
const root = mkdtempSync(join(tmpdir(), 'nerobotmux-foundation-'));
try {
  const host = new ManagerHost(adapter, join(root, 'foundation.json'));
  let wakes = 0;
  host.onWake(() => { wakes++; });
  await host.acceptInput({ source: 'smoke', sourceEventId: 'event-1', text: 'hello', receivedAt: Date.now() });
  assert.equal(await host.wakeDue(Date.now() - 1_000), 0);
  assert.equal(await host.wakeDue(Date.now()), 1);
  assert.equal(wakes, 1);

  const child = await host.startExecution({ prompt: 'work' });
  await host.observe(child.id);
  host.queueInject(child.id, 'follow-up', 'same-control');
  host.queueInject(child.id, 'duplicate', 'same-control');
  assert.equal(await host.drain(child.id), 1);
  assert.deepEqual(adapter.calls, ['start', 'observe:backend-1', 'inject:backend-1:follow-up']);

  const lark = normalizeLarkEvent({
    event_id: 'lark-event',
    sender: { sender_id: { open_id: 'ou_smoke' }, sender_type: 'user' },
    message: { message_id: 'message', chat_id: 'oc_smoke', chat_type: 'group', message_type: 'text', content: JSON.stringify({ text: 'hello from Lark' }) },
  });
  assert.equal(lark?.text, 'hello from Lark');
  console.log('NeroBotmux foundation smoke: PASS');
} finally {
  rmSync(root, { recursive: true, force: true });
}

