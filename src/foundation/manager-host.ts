import { randomUUID } from 'node:crypto';
import type { ArchiveRecord, ExecutionAdapter, ExecutionRequest, InputEnvelope, LogicalSession, OutputEnvelope } from './contracts.js';
import { contextEntry, ContextLedger } from './context.js';
import { FoundationStore } from './store.js';
import { SessionSupervisor } from './supervisor.js';
import { WakeScheduler } from './wake-scheduler.js';

export interface ManagerWakeHandler { (reason: string, session: LogicalSession): Promise<void> | void; }

export class ManagerHost {
  readonly store: FoundationStore;
  readonly supervisor: SessionSupervisor;
  readonly scheduler: WakeScheduler;
  readonly context: ContextLedger;
  readonly manager: LogicalSession;
  private wakeHandler?: ManagerWakeHandler;

  constructor(adapter: ExecutionAdapter, filePath?: string) {
    this.store = new FoundationStore(filePath); this.supervisor = new SessionSupervisor(this.store, adapter);
    this.scheduler = new WakeScheduler(this.store); this.context = new ContextLedger(this.store);
    this.manager = this.supervisor.existingManager() ?? this.supervisor.createManager();
  }
  onWake(handler: ManagerWakeHandler): void { this.wakeHandler = handler; }
  async acceptInput(input: InputEnvelope): Promise<void> {
    this.context.append(this.manager.id, contextEntry('user', input.text));
    this.store.appendEvent({ id: randomUUID(), sessionId: this.manager.id, type: 'input.received', at: Date.now(), data: { source: input.source, conversationId: input.conversationId ?? '' } });
    this.scheduler.schedule(this.manager.id, `input:${input.sourceEventId ?? randomUUID()}`, Date.now());
  }
  async wakeDue(now = Date.now()): Promise<number> {
    let count = 0;
    for (const wake of this.scheduler.due(now)) {
      this.scheduler.claim(wake.id);
      try { if (this.wakeHandler) await this.wakeHandler(wake.reason, this.manager); this.scheduler.complete(wake.id); count++; }
      catch (error) { this.scheduler.fail(wake.id, error); throw error; }
    }
    return count;
  }
  async startExecution(request: ExecutionRequest): Promise<LogicalSession> { return this.supervisor.startExecution(this.manager.id, request); }
  async observe(sessionId: string) { return this.supervisor.observe(sessionId); }
  queueInject(sessionId: string, payload: string, key?: string) { return this.supervisor.enqueue(sessionId, 'inject', payload, key); }
  queueInterrupt(sessionId: string, key?: string) { return this.supervisor.enqueue(sessionId, 'interrupt', undefined, key); }
  queueClose(sessionId: string, key?: string) { return this.supervisor.enqueue(sessionId, 'close', undefined, key); }
  async drain(sessionId: string) { return this.supervisor.drain(sessionId); }
  scheduleJob(reason: string, dueAt: number, opts: { startsExecution?: boolean } = {}): void {
    if (opts.startsExecution) throw new Error('Scheduled jobs cannot start execution sessions');
    this.scheduler.schedule(this.manager.id, `scheduled:${reason}`, dueAt);
  }
  archive(sessionId: string, reason: string, summary?: string): ArchiveRecord {
    const session = this.store.sessions().find(s => s.id === sessionId); if (!session) throw new Error(`Unknown session ${sessionId}`);
    const record: ArchiveRecord = { sessionId, kind: session.kind, archivedAt: Date.now(), reason, finalStatus: session.status, summary, eventCount: this.store.events(sessionId).length };
    this.store.addArchive(record); return record;
  }
  output(destination: string, text: string, conversationId?: string): OutputEnvelope { return { destination, text, conversationId }; }
}

