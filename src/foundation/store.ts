import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';
import type { ArchiveRecord, ContextEpoch, ControlMessage, LogicalSession, RuntimeEvent, WakeRequest } from './contracts.js';

export interface FoundationState {
  sessions: LogicalSession[];
  events: RuntimeEvent[];
  controls: ControlMessage[];
  wakes: WakeRequest[];
  archives: ArchiveRecord[];
  epochs: ContextEpoch[];
}

const EMPTY_STATE: FoundationState = { sessions: [], events: [], controls: [], wakes: [], archives: [], epochs: [] };

export class FoundationStore {
  private state: FoundationState;
  private readonly filePath?: string;

  constructor(filePath?: string) {
    this.filePath = filePath;
    this.state = this.read();
  }

  private read(): FoundationState {
    if (!this.filePath || !existsSync(this.filePath)) return structuredClone(EMPTY_STATE);
    try {
      const parsed = JSON.parse(readFileSync(this.filePath, 'utf8')) as Partial<FoundationState>;
      return {
        sessions: parsed.sessions ?? [], events: parsed.events ?? [], controls: parsed.controls ?? [],
        wakes: parsed.wakes ?? [], archives: parsed.archives ?? [], epochs: parsed.epochs ?? [],
      };
    } catch { return structuredClone(EMPTY_STATE); }
  }

  private persist(): void {
    if (!this.filePath) return;
    mkdirSync(dirname(this.filePath), { recursive: true });
    const temp = `${this.filePath}.tmp-${process.pid}`;
    writeFileSync(temp, JSON.stringify(this.state, null, 2) + '\n', 'utf8');
    renameSync(temp, this.filePath);
  }

  snapshot(): FoundationState { return structuredClone(this.state); }
  sessions(): LogicalSession[] { return structuredClone(this.state.sessions); }
  events(sessionId?: string): RuntimeEvent[] { return structuredClone(this.state.events.filter(e => !sessionId || e.sessionId === sessionId)); }
  controls(sessionId?: string): ControlMessage[] { return structuredClone(this.state.controls.filter(c => !sessionId || c.sessionId === sessionId)); }
  wakes(sessionId?: string): WakeRequest[] { return structuredClone(this.state.wakes.filter(w => !sessionId || w.sessionId === sessionId)); }
  archives(): ArchiveRecord[] { return structuredClone(this.state.archives); }
  epochs(sessionId: string): ContextEpoch[] { return structuredClone(this.state.epochs.filter(e => e.sessionId === sessionId)); }

  upsertSession(session: LogicalSession): void {
    const index = this.state.sessions.findIndex(s => s.id === session.id);
    if (index < 0) this.state.sessions.push(structuredClone(session)); else this.state.sessions[index] = structuredClone(session);
    this.persist();
  }
  appendEvent(event: RuntimeEvent): void { this.state.events.push(structuredClone(event)); this.persist(); }
  enqueueControl(control: ControlMessage): void { this.state.controls.push(structuredClone(control)); this.persist(); }
  markControlDelivered(id: string, at: number): void {
    const control = this.state.controls.find(c => c.id === id); if (control) control.deliveredAt = at; this.persist();
  }
  addWake(wake: WakeRequest): void { this.state.wakes.push(structuredClone(wake)); this.persist(); }
  updateWake(wake: WakeRequest): void {
    const index = this.state.wakes.findIndex(w => w.id === wake.id); if (index >= 0) this.state.wakes[index] = structuredClone(wake); this.persist();
  }
  addArchive(record: ArchiveRecord): void { this.state.archives.push(structuredClone(record)); this.persist(); }
  saveEpoch(epoch: ContextEpoch): void {
    const index = this.state.epochs.findIndex(e => e.sessionId === epoch.sessionId && e.epoch === epoch.epoch);
    if (index < 0) this.state.epochs.push(structuredClone(epoch)); else this.state.epochs[index] = structuredClone(epoch); this.persist();
  }
}

