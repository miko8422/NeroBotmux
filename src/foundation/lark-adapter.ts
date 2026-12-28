import type { InputEnvelope, OutputEnvelope } from './contracts.js';
import type { ManagerHost } from './manager-host.js';

export interface LarkTransport {
  send(output: OutputEnvelope): Promise<void>;
  history?(conversationId: string, limit?: number): Promise<unknown[]>;
}

export interface LarkEventLike {
  event_id?: string;
  sender?: { sender_id?: { open_id?: string; union_id?: string; user_id?: string }; sender_type?: string };
  message?: { message_id?: string; chat_id?: string; chat_type?: string; content?: string; message_type?: string };
}

export function normalizeLarkEvent(event: LarkEventLike, now = Date.now()): InputEnvelope | null {
  const message = event.message; if (!message || typeof message.content !== 'string') return null;
  let text = message.content;
  if (message.message_type === 'text') { try { const parsed = JSON.parse(text); if (typeof parsed?.text === 'string') text = parsed.text; } catch { /* keep raw text */ } }
  if (!text.trim()) return null;
  const sender = event.sender?.sender_id;
  return { source: 'lark', sourceEventId: event.event_id ?? message.message_id, senderId: sender?.open_id ?? sender?.union_id ?? sender?.user_id, conversationId: message.chat_id, text, receivedAt: now, metadata: { chatType: message.chat_type ?? 'unknown', senderType: event.sender?.sender_type ?? 'unknown' } };
}

export class LarkIngress {
  private readonly host: ManagerHost;
  private readonly transport: LarkTransport;
  constructor(host: ManagerHost, transport: LarkTransport) { this.host = host; this.transport = transport; }
  async receive(event: LarkEventLike): Promise<InputEnvelope | null> { const input = normalizeLarkEvent(event); if (!input) return null; await this.host.acceptInput(input); return input; }
  async reply(destination: string, text: string, conversationId?: string): Promise<void> { await this.transport.send(this.host.output(destination, text, conversationId)); }
}

