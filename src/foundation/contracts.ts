import type { JsonValue } from './json.js';

export type SessionKind = 'manager' | 'execution';
export type SessionStatus = 'starting' | 'running' | 'sleeping' | 'completed' | 'failed' | 'closed';
export type ControlKind = 'inject' | 'interrupt' | 'close';

export interface LogicalSession {
  id: string;
  kind: SessionKind;
  status: SessionStatus;
  title?: string;
  parentId?: string;
  createdAt: number;
  updatedAt: number;
  closedAt?: number;
  metadata: Record<string, JsonValue>;
}

export interface SessionObservation {
  sessionId: string;
  status: SessionStatus;
  turn?: 'idle' | 'working' | 'blocked' | 'unknown';
  summary?: string;
  lastActivityAt?: number;
  details?: Record<string, JsonValue>;
}

export interface ExecutionRequest {
  title?: string;
  prompt: string;
  cwd?: string;
  runtime?: string;
  model?: string;
  metadata?: Record<string, JsonValue>;
}

export interface ControlMessage {
  id: string;
  sessionId: string;
  kind: ControlKind;
  payload?: string;
  createdAt: number;
  deliveredAt?: number;
  idempotencyKey?: string;
}

export interface WakeRequest {
  id: string;
  sessionId: string;
  reason: string;
  dueAt: number;
  createdAt: number;
  claimedAt?: number;
  completedAt?: number;
  failedAt?: number;
  error?: string;
  recurringMs?: number;
}

export interface RuntimeEvent {
  id: string;
  sessionId: string;
  type: string;
  at: number;
  data?: Record<string, JsonValue>;
}

export interface ArchiveRecord {
  sessionId: string;
  kind: SessionKind;
  archivedAt: number;
  reason: string;
  finalStatus: SessionStatus;
  summary?: string;
  eventCount: number;
}

export interface ContextEpoch {
  sessionId: string;
  epoch: number;
  createdAt: number;
  closedAt?: number;
  handoff?: string;
  entries: ContextEntry[];
}

export interface ContextEntry {
  role: 'user' | 'manager' | 'system' | 'tool';
  content: string;
  at: number;
}

export interface InputEnvelope {
  source: string;
  sourceEventId?: string;
  senderId?: string;
  conversationId?: string;
  text: string;
  receivedAt: number;
  metadata?: Record<string, JsonValue>;
}

export interface OutputEnvelope {
  destination: string;
  conversationId?: string;
  text: string;
  replyTo?: string;
  metadata?: Record<string, JsonValue>;
}

export interface ExecutionAdapter {
  start(request: ExecutionRequest): Promise<{ backendSessionId: string }>;
  observe(backendSessionId: string): Promise<SessionObservation>;
  inject(backendSessionId: string, payload: string): Promise<void>;
  interrupt(backendSessionId: string): Promise<void>;
  close(backendSessionId: string): Promise<void>;
}

/** The narrow capability expected from the native botmux kernel. */
export interface BotmuxKernel {
  launch(request: ExecutionRequest): Promise<{ sessionId: string }>;
  observe(sessionId: string): Promise<SessionObservation>;
  inject(sessionId: string, payload: string): Promise<void>;
  interrupt(sessionId: string): Promise<void>;
  close(sessionId: string): Promise<void>;
}

