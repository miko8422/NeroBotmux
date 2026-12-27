// Per-profile executor bots. Each team member / group runs coding sessions on
// its own apiOnly bot `local_<profile>_<cli>`: no Feishu connection, its own
// BOT_HOME (so its own Codex history and session store), and botmux's sandbox
// limiting every session to the profile's workspace folders. Entries are
// written into bots.json under botmux's own config lock and started with
// `botmux start-bot` without touching other bots.
import { realpathSync } from 'node:fs';
import { readRawConfig, writeRawConfigAtomic } from '../services/config-store.js';
import { withFileLock } from '../utils/file-lock.js';
import type { ManagerUser, UserStore } from './users.js';

/** CLIs an executor can run today (tier 1; tier 2 comes with phase 5). */
export const EXECUTOR_CLIS = ['codex', 'antigravity'] as const;
export type ExecutorCli = typeof EXECUTOR_CLIS[number];

export function isExecutorCli(cli: string): cli is ExecutorCli {
  return (EXECUTOR_CLIS as readonly string[]).includes(cli);
}

export function executorAppId(profileId: string, cli: ExecutorCli): string {
  return `local_${profileId}_${cli.replace(/[^a-z0-9]/g, '')}`;
}

function real(p: string): string {
  try { return realpathSync(p); } catch { return p; }
}

/** bots.json entry for a profile's executor (fields MikuDance owns). */
export function executorEntry(profile: ManagerUser, cli: ExecutorCli, template?: Record<string, unknown>): Record<string, unknown> {
  const roots = profile.roots.map(real);
  if (!roots.length) throw new Error(`${profile.userId} has no workspace folder; add one first`);
  return {
    larkAppId: executorAppId(profile.userId, cli),
    apiOnly: true,
    cliId: cli,
    ...(typeof template?.cliPathOverride === 'string' ? { cliPathOverride: template.cliPathOverride } : {}),
    ...(cli === 'codex' ? { codexAuthSync: 'shared' } : {}),
    sandbox: true,
    defaultWorkingDir: roots[0],
    sandboxPaths: { readWrite: roots.slice(1), readOnly: [], deny: [] },
    vcMeetingAgent: { enabled: false },
  };
}

export interface ExecutorDeps {
  botsPath: string;
  users: UserStore;
  /** `botmux start-bot` / restart for one bot. */
  startBot(appId: string): Promise<void>;
  restartBot(appId: string): Promise<void>;
  isOnline(appId: string): boolean;
  sleep(ms: number): Promise<void>;
}

/**
 * Make sure `profile` has a running executor for `cli` whose sandbox matches
 * its current workspace folders. Returns the executor's bot id.
 */
export async function ensureExecutor(profile: ManagerUser, cli: ExecutorCli, deps: ExecutorDeps, opts: { waitMs?: number } = {}): Promise<string> {
  const appId = executorAppId(profile.userId, cli);
  const outcome = await withFileLock(deps.botsPath, async () => {
    const raw = await readRawConfig(deps.botsPath);
    const template = raw.find((b: Record<string, unknown>) => b.cliId === cli && b.apiOnly === true && !String(b.larkAppId).startsWith('local_'))
      ?? raw.find((b: Record<string, unknown>) => b.cliId === cli);
    const wanted = executorEntry(profile, cli, template);
    const idx = raw.findIndex((b: Record<string, unknown>) => b.larkAppId === appId);
    if (idx < 0) {
      raw.push(wanted);
      await writeRawConfigAtomic(deps.botsPath, raw);
      return 'created' as const;
    }
    const current = raw[idx];
    const changed = JSON.stringify([current.defaultWorkingDir, current.sandboxPaths, current.sandbox, current.apiOnly])
      !== JSON.stringify([wanted.defaultWorkingDir, wanted.sandboxPaths, wanted.sandbox, wanted.apiOnly]);
    if (!changed) return 'unchanged' as const;
    raw[idx] = { ...current, ...wanted };
    await writeRawConfigAtomic(deps.botsPath, raw);
    return 'updated' as const;
  });
  if (outcome === 'created' || !deps.isOnline(appId)) await deps.startBot(appId);
  else if (outcome === 'updated') await deps.restartBot(appId);
  const executors = { ...(profile.settings.executors ?? {}), [cli]: appId };
  if (profile.settings.executors?.[cli] !== appId) deps.users.update(profile.userId, { settings: { ...profile.settings, executors } });
  const deadline = Date.now() + (opts.waitMs ?? 90_000);
  while (!deps.isOnline(appId)) {
    if (Date.now() >= deadline) throw new Error(`executor ${appId} did not come online; check \`botmux logs\``);
    await deps.sleep(1500);
  }
  return appId;
}

/** Re-apply a profile's folders to all its executors (after roots change). */
export async function syncExecutors(profile: ManagerUser, deps: ExecutorDeps): Promise<string[]> {
  const out: string[] = [];
  for (const cli of Object.keys(profile.settings.executors ?? {})) {
    if (isExecutorCli(cli)) out.push(await ensureExecutor(profile, cli, deps));
  }
  return out;
}

/** Remove a profile's executors from bots.json (caller stops them). */
export async function removeExecutors(profile: ManagerUser, botsPath: string): Promise<string[]> {
  const ids = Object.values(profile.settings.executors ?? {});
  if (!ids.length) return [];
  await withFileLock(botsPath, async () => {
    const raw = await readRawConfig(botsPath);
    await writeRawConfigAtomic(botsPath, raw.filter((b: Record<string, unknown>) => !ids.includes(String(b.larkAppId))));
  });
  return ids;
}
