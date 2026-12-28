/** Thin, fail-safe bridge to the bundled Human-RSI Python service. */
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync } from 'node:fs';
import { homedir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export interface HumanRsiOptions { dataDir?: string; python?: string; dbPath?: string; }

function serviceRoot(): string {
  const adjacent = resolve(fileURLToPath(new URL('../../services/human-rsi-bank', import.meta.url)));
  return resolve(process.env.HRSI_SERVICE_ROOT ?? (existsSync(join(adjacent, 'adapters', 'cli', 'main.py')) ? adjacent : join(process.cwd(), 'services', 'human-rsi-bank')));
}
export function humanRsiDbPath(dataDir?: string): string {
  return process.env.HRSI_DB_PATH ?? join(dataDir ?? process.env.SESSION_DATA_DIR ?? join(homedir(), '.botmux'), 'human-rsi', 'bank.sqlite3');
}

async function runPython(args: string[], input?: string, options: HumanRsiOptions = {}): Promise<any> {
  const root = serviceRoot();
  if (!existsSync(join(root, 'adapters', 'cli', 'main.py'))) throw new Error(`Human-RSI service missing at ${root}`);
  const python = options.python ?? process.env.HRSI_PYTHON ?? 'python3';
  const db = options.dbPath ?? humanRsiDbPath(options.dataDir);
  mkdirSync(join(db, '..'), { recursive: true });
  const argv = ['-m', 'adapters.cli.main', '--db', db, ...args];
  return await new Promise((resolveRun, reject) => {
    const child = spawn(python, argv, { cwd: root, env: { ...process.env, PYTHONPATH: root }, stdio: ['pipe', 'pipe', 'pipe'] });
    let stdout = ''; let stderr = '';
    child.stdout.on('data', c => { stdout += String(c); });
    child.stderr.on('data', c => { stderr += String(c); });
    child.on('error', reject);
    child.on('exit', code => {
      if (code !== 0) return reject(new Error(stderr.trim() || `Human-RSI exited with ${code}`));
      try { resolveRun(JSON.parse(stdout)); } catch { reject(new Error(`Human-RSI returned invalid JSON: ${stdout.slice(0, 300)}`)); }
    });
    if (input !== undefined) child.stdin.end(input); else child.stdin.end();
  });
}

async function seedIfNew(options: HumanRsiOptions): Promise<void> {
  const db = options.dbPath ?? humanRsiDbPath(options.dataDir);
  if (existsSync(db)) return;
  const root = serviceRoot();
  const python = options.python ?? process.env.HRSI_PYTHON ?? 'python3';
  await new Promise<void>((resolveRun, reject) => {
    const child = spawn(python, ['scripts/seed_ontology.py', '--db', db], { cwd: root, env: { ...process.env, PYTHONPATH: root }, stdio: ['ignore', 'pipe', 'pipe'] });
    let error = ''; child.stderr.on('data', c => { error += String(c); });
    child.on('error', reject); child.on('exit', code => code === 0 ? resolveRun() : reject(new Error(error || `ontology seed failed (${code})`)));
  });
}

export async function ensureHumanRsiUser(userId: string, displayName = userId, options: HumanRsiOptions = {}): Promise<void> {
  await seedIfNew(options);
  try { await runPython(['add-user', displayName, '--user-id', userId], undefined, options); } catch (error) {
    // An existing user is expected on every invocation. Other failures remain visible.
    if (!String(error).toLowerCase().includes('unique') && !String(error).toLowerCase().includes('constraint')) throw error;
  }
}

export async function humanRsiCommand(command: string, args: string[], userId: string, options: HumanRsiOptions = {}): Promise<any> {
  await ensureHumanRsiUser(userId, userId, options);
  switch (command) {
    case 'search': return runPython(['search', args.join(' '), ...(args.includes('--limit') ? [] : [])], undefined, options);
    case 'context': return runPython(['context', userId, args.join(' ')], undefined, options);
    case 'plan': return runPython(['plan', userId, args.join(' ')], undefined, options);
    case 'probe': return runPython(['probe', userId, args[0] ?? ''], undefined, options);
    case 'mastery': return runPython(['state', userId, args[0] ?? ''], undefined, options);
    case 'reviews': return runPython(['reviews', userId], undefined, options);
    case 'proposals': return runPython(['proposals', userId, '--status', args[0] ?? 'pending'], undefined, options);
    case 'approve': return runPython(['approve', args[0] ?? '', ...(args[1] ? ['--note', args.slice(1).join(' ')] : [])], undefined, options);
    case 'reject': return runPython(['reject', args[0] ?? '', ...(args[1] ? ['--note', args.slice(1).join(' ')] : [])], undefined, options);
    case 'state': return runPython(['dashboard', userId], undefined, options);
    default: throw new Error(`unknown human-rsi command: ${command}`);
  }
}

/** Curate a transcript. Deliberately throws so rotation can log and degrade safely. */
export async function curateHumanRsi(userId: string, transcript: Array<{ role: string; text: string; at: number }>, options: HumanRsiOptions = {}): Promise<any> {
  await ensureHumanRsiUser(userId, userId, options);
  const payload = JSON.stringify(transcript.map((m, i) => ({ event_id: `${userId}:${m.at}:${i}`, role: m.role, content: m.text, timestamp: new Date(m.at).toISOString(), source_type: 'chat' })));
  const result = await runPython(['curate', userId, '--input', '-'], payload, options);
  const rows = Array.isArray(result) ? result : [result];
  return { results: rows, proposals: rows.flatMap(row => Array.isArray(row?.proposals) ? row.proposals : []), evidence: rows.flatMap(row => Array.isArray(row?.evidence) ? row.evidence : []) };
}
