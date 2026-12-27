import { randomUUID } from 'node:crypto';
import type { WakeRequest } from './contracts.js';
import { FoundationStore } from './store.js';

export class WakeScheduler {
  private readonly store: FoundationStore;
  constructor(store: FoundationStore) { this.store = store; }
  schedule(sessionId: string, reason: string, dueAt: number, recurringMs?: number): WakeRequest {
    const wake: WakeRequest = { id: randomUUID(), sessionId, reason, dueAt, createdAt: Date.now(), ...(recurringMs ? { recurringMs } : {}) };
    this.store.addWake(wake); return wake;
  }
  due(now = Date.now()): WakeRequest[] {
    return this.store.wakes().filter(w => w.dueAt <= now && !w.completedAt && !w.failedAt && !w.claimedAt);
  }
  claim(id: string): WakeRequest { const wake = this.require(id); wake.claimedAt = Date.now(); this.store.updateWake(wake); return wake; }
  complete(id: string): WakeRequest {
    const wake = this.require(id); wake.completedAt = Date.now(); this.store.updateWake(wake);
    if (wake.recurringMs) this.schedule(wake.sessionId, wake.reason, wake.completedAt + wake.recurringMs, wake.recurringMs);
    return wake;
  }
  fail(id: string, error: unknown): WakeRequest { const wake = this.require(id); wake.failedAt = Date.now(); wake.error = String(error); this.store.updateWake(wake); return wake; }
  private require(id: string): WakeRequest { const wake = this.store.wakes().find(w => w.id === id); if (!wake) throw new Error(`Unknown wake ${id}`); return wake; }
}

