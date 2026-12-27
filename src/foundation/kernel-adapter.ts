import type { BotmuxKernel, ExecutionAdapter, ExecutionRequest, SessionObservation } from './contracts.js';

/** Adapter boundary for the native botmux kernel. No manager or platform policy belongs here. */
export class BotmuxKernelAdapter implements ExecutionAdapter {
  constructor(private readonly kernel: BotmuxKernel) {}
  async start(request: ExecutionRequest): Promise<{ backendSessionId: string }> {
    return { backendSessionId: (await this.kernel.launch(request)).sessionId };
  }
  observe(backendSessionId: string): Promise<SessionObservation> { return this.kernel.observe(backendSessionId); }
  inject(backendSessionId: string, payload: string): Promise<void> { return this.kernel.inject(backendSessionId, payload); }
  interrupt(backendSessionId: string): Promise<void> { return this.kernel.interrupt(backendSessionId); }
  close(backendSessionId: string): Promise<void> { return this.kernel.close(backendSessionId); }
}

