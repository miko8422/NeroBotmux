import { describe, expect, it } from 'vitest';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { ManagerHost, normalizeLarkEvent, type ExecutionAdapter, type ExecutionRequest, type SessionObservation } from '../src/foundation/index.js';

class FakeAdapter implements ExecutionAdapter {
  readonly calls: string[] = [];
  async start(_request: ExecutionRequest) { this.calls.push('start'); return { backendSessionId: 'backend-1' }; }
  async observe(id: string): Promise<SessionObservation> { this.calls.push(`observe:${id}`); return { sessionId: id, status: 'running', turn: 'working' }; }
  async inject(id: string, payload: string) { this.calls.push(`inject:${id}:${payload}`); }
  async interrupt(id: string) { this.calls.push(`interrupt:${id}`); }
  async close(id: string) { this.calls.push(`close:${id}`); }
}

describe('NeroBotmux foundation', () => {
  it('wakes only when an input is due and keeps observation non-destructive', async () => {
    const adapter = new FakeAdapter(); const host = new ManagerHost(adapter);
    let wakes = 0; host.onWake(() => { wakes++; });
    await host.acceptInput({ source: 'test', sourceEventId: 'evt-1', text: 'hello', receivedAt: Date.now() });
    expect(wakes).toBe(0);
    expect(await host.wakeDue(Date.now() - 1_000)).toBe(0);
    expect(await host.wakeDue(Date.now())).toBe(1);
    const child = await host.startExecution({ prompt: 'work' });
    await host.observe(child.id);
    expect(adapter.calls).toEqual(['start', 'observe:backend-1']);
  });

  it('deduplicates queued controls and drains them in order', async () => {
    const adapter = new FakeAdapter(); const host = new ManagerHost(adapter);
    const child = await host.startExecution({ prompt: 'work' });
    host.queueInject(child.id, 'one', 'same'); host.queueInject(child.id, 'duplicate', 'same'); host.queueInterrupt(child.id);
    expect(await host.drain(child.id)).toBe(2);
    expect(adapter.calls.slice(1)).toEqual(['inject:backend-1:one', 'interrupt:backend-1']);
  });

  it('keeps epoch handoff and rejects scheduled execution creation', () => {
    const host = new ManagerHost(new FakeAdapter());
    for (let i = 0; i < 81; i++) host.context.append(host.manager.id, { role: 'user', content: 'x', at: Date.now() });
    expect(host.context.current(host.manager.id).epoch).toBe(2);
    expect(() => host.scheduleJob('tick', Date.now(), { startsExecution: true })).toThrow('cannot start execution');
  });

  it('normalizes Lark text events without depending on the SDK', () => {
    const input = normalizeLarkEvent({ event_id: 'e1', sender: { sender_id: { open_id: 'ou_1' }, sender_type: 'user' }, message: { message_id: 'm1', chat_id: 'c1', chat_type: 'group', message_type: 'text', content: JSON.stringify({ text: 'hello' }) } });
    expect(input).toMatchObject({ source: 'lark', sourceEventId: 'e1', senderId: 'ou_1', conversationId: 'c1', text: 'hello' });
  });

  it('reopens the same durable Manager session and keeps an archive queryable', async () => {
    const root = mkdtempSync(join(tmpdir(), 'nerobotmux-'));
    try {
      const first = new ManagerHost(new FakeAdapter(), join(root, 'foundation.json'));
      const managerId = first.manager.id;
      const child = await first.startExecution({ prompt: 'persisted work' });
      await first.supervisor.close(child.id, 'done');
      first.archive(child.id, 'done', 'completed by test');
      const second = new ManagerHost(new FakeAdapter(), join(root, 'foundation.json'));
      expect(second.manager.id).toBe(managerId);
      expect(second.store.archives()).toHaveLength(1);
      expect(second.store.archives()[0]?.summary).toBe('completed by test');
    } finally { rmSync(root, { recursive: true, force: true }); }
  });
});

