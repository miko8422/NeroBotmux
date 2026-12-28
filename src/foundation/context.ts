import type { ContextEntry, ContextEpoch } from './contracts.js';
import { FoundationStore } from './store.js';

export interface ContextPolicy { maxEntries: number; maxChars: number; }

export class ContextLedger {
  private readonly store: FoundationStore;
  private readonly policy: ContextPolicy;

  constructor(store: FoundationStore, policy: ContextPolicy = { maxEntries: 80, maxChars: 48_000 }) {
    this.store = store;
    this.policy = policy;
  }

  current(sessionId: string): ContextEpoch {
    const epochs = this.store.epochs(sessionId);
    return epochs.at(-1) ?? this.create(sessionId, 1);
  }

  append(sessionId: string, entry: ContextEntry): ContextEpoch {
    const epoch = this.current(sessionId);
    epoch.entries.push(entry);
    if (this.size(epoch.entries) > this.policy.maxChars || epoch.entries.length > this.policy.maxEntries) {
      return this.rotate(sessionId, epoch);
    }
    this.store.saveEpoch(epoch);
    return epoch;
  }

  rotate(sessionId: string, previous = this.current(sessionId)): ContextEpoch {
    const handoff = summarize(previous.entries);
    previous.closedAt = Date.now();
    previous.handoff = handoff;
    this.store.saveEpoch(previous);
    return this.create(sessionId, previous.epoch + 1, handoff);
  }

  private create(sessionId: string, epoch: number, handoff?: string): ContextEpoch {
    const value: ContextEpoch = { sessionId, epoch, createdAt: Date.now(), entries: [], ...(handoff ? { handoff } : {}) };
    this.store.saveEpoch(value);
    return value;
  }
  private size(entries: ContextEntry[]): number { return entries.reduce((n, e) => n + e.content.length, 0); }
}

function summarize(entries: ContextEntry[]): string {
  const tail = entries.slice(-8).map(e => `${e.role}: ${e.content}`).join('\n');
  return tail.length <= 2_000 ? tail : tail.slice(-2_000);
}

export function contextEntry(role: ContextEntry['role'], content: string): ContextEntry {
  return { role, content, at: Date.now() };
}

