import type { ExecutionRequest, InputEnvelope } from './contracts.js';
import type { ManagerHost } from './manager-host.js';

/** In-process API surface for HTTP, CLI, Lark and future ingress adapters. */
export class FoundationRuntimeApi {
  private readonly host: ManagerHost;
  constructor(host: ManagerHost) { this.host = host; }
  sessions() { return this.host.store.sessions(); }
  events(sessionId?: string) { return this.host.store.events(sessionId); }
  archives() { return this.host.store.archives(); }
  receive(input: InputEnvelope): Promise<void> { return this.host.acceptInput(input); }
  launch(request: ExecutionRequest) { return this.host.startExecution(request); }
  observe(sessionId: string) { return this.host.observe(sessionId); }
  inject(sessionId: string, payload: string, idempotencyKey?: string) { return this.host.queueInject(sessionId, payload, idempotencyKey); }
  interrupt(sessionId: string, idempotencyKey?: string) { return this.host.queueInterrupt(sessionId, idempotencyKey); }
  close(sessionId: string, idempotencyKey?: string) { return this.host.queueClose(sessionId, idempotencyKey); }
  drain(sessionId: string) { return this.host.drain(sessionId); }
  wake(now = Date.now()) { return this.host.wakeDue(now); }
}

