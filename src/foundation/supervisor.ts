import { randomUUID } from 'node:crypto';
import type { ControlMessage, ExecutionAdapter, ExecutionRequest, LogicalSession, RuntimeEvent, SessionObservation, SessionStatus } from './contracts.js';
import { FoundationStore } from './store.js';

export class SessionSupervisor {
  private readonly store: FoundationStore;
  private readonly adapter: ExecutionAdapter;

  constructor(store: FoundationStore, adapter: ExecutionAdapter) {
    this.store = store;
    this.adapter = adapter;
  }

  existingManager(): LogicalSession | undefined {
    return this.store.sessions().filter(s => s.kind === 'manager' && s.status !== 'closed').at(-1);
  }

  createManager(metadata: Record<string, any> = {}): LogicalSession {
    const now = Date.now();
    const session: LogicalSession = { id: randomUUID(), kind: 'manager', status: 'running', createdAt: now, updatedAt: now, metadata };
    this.store.upsertSession(session); this.event(session, 'manager.created'); return session;
  }

  async startExecution(parentId: string, request: ExecutionRequest): Promise<LogicalSession> {
    const now = Date.now();
    const session: LogicalSession = { id: randomUUID(), kind: 'execution', status: 'starting', title: request.title, parentId, createdAt: now, updatedAt: now, metadata: request.metadata ?? {} };
    this.store.upsertSession(session); this.event(session, 'execution.starting');
    try {
      const started = await this.adapter.start(request);
      session.metadata.backendSessionId = started.backendSessionId;
      session.status = 'running'; session.updatedAt = Date.now();
      this.store.upsertSession(session); this.event(session, 'execution.started');
      return session;
    } catch (error) {
      session.status = 'failed'; session.updatedAt = Date.now();
      this.store.upsertSession(session); this.event(session, 'execution.failed', { error: String(error) });
      throw error;
    }
  }

  async observe(sessionId: string): Promise<SessionObservation> {
    const session = this.require(sessionId);
    const backendId = String(session.metadata.backendSessionId ?? session.id);
    // Observation is deliberately read-only. It never injects, interrupts, or resumes a session.
    const observation = await this.adapter.observe(backendId);
    session.status = mapStatus(observation.status, session.status); session.updatedAt = Date.now(); this.store.upsertSession(session);
    this.event(session, 'session.observed', { status: observation.status, turn: observation.turn ?? 'unknown' });
    return observation;
  }

  enqueue(sessionId: string, kind: ControlMessage['kind'], payload?: string, idempotencyKey?: string): ControlMessage {
    this.require(sessionId);
    const existing = idempotencyKey && this.store.controls(sessionId).find(c => c.idempotencyKey === idempotencyKey);
    if (existing) return existing;
    const control: ControlMessage = { id: randomUUID(), sessionId, kind, payload, createdAt: Date.now(), ...(idempotencyKey ? { idempotencyKey } : {}) };
    this.store.enqueueControl(control); this.event(this.require(sessionId), `control.queued.${kind}`); return control;
  }

  async drain(sessionId: string): Promise<number> {
    const session = this.require(sessionId); const backendId = String(session.metadata.backendSessionId ?? session.id);
    const pending = this.store.controls(sessionId).filter(c => !c.deliveredAt);
    for (const control of pending) {
      if (control.kind === 'inject') await this.adapter.inject(backendId, control.payload ?? '');
      else if (control.kind === 'interrupt') await this.adapter.interrupt(backendId);
      else await this.adapter.close(backendId);
      this.store.markControlDelivered(control.id, Date.now()); this.event(session, `control.delivered.${control.kind}`);
    }
    return pending.length;
  }

  async close(sessionId: string, reason = 'closed'): Promise<void> {
    const session = this.require(sessionId); const backendId = String(session.metadata.backendSessionId ?? session.id);
    if (session.kind === 'execution' && !session.closedAt) await this.adapter.close(backendId);
    session.status = 'closed'; session.closedAt = Date.now(); session.updatedAt = session.closedAt; this.store.upsertSession(session); this.event(session, 'session.closed', { reason });
  }

  private require(id: string): LogicalSession { const session = this.store.sessions().find(s => s.id === id); if (!session) throw new Error(`Unknown session ${id}`); return session; }
  private event(session: LogicalSession, type: string, data?: Record<string, any>): void { const event: RuntimeEvent = { id: randomUUID(), sessionId: session.id, type, at: Date.now(), data }; this.store.appendEvent(event); }
}

function mapStatus(observed: SessionStatus, previous: SessionStatus): SessionStatus {
  if (observed === 'completed' || observed === 'failed' || observed === 'closed') return observed;
  if (observed === 'running' || observed === 'sleeping') return observed;
  return previous === 'starting' ? 'running' : previous;
}

