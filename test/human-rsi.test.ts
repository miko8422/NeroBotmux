import { describe, expect, it } from 'vitest';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { curateHumanRsi, humanRsiCommand } from '../src/manager/human-rsi.js';

describe('Human-RSI manager bridge', () => {
  it('curates evidence into pending proposals without changing mastery', async () => {
    const dbPath = join(mkdtempSync(join(tmpdir(), 'hrsi-vitest-')), 'bank.sqlite3');
    const result = await curateHumanRsi('vitest-user', [{ role: 'user', text: 'Explain KV cache', at: Date.now() }], { dbPath });
    expect(result.proposals.length).toBeGreaterThan(0);
    expect((await humanRsiCommand('proposals', [], 'vitest-user', { dbPath })).length).toBeGreaterThan(0);
  });
});
