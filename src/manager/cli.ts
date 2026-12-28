// `botmux manager …` — the tool manager_bot uses to inspect, launch, link and
// close sessions across every bot. Also usable by hand from a terminal.
import { randomUUID } from 'node:crypto';
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { resolveBotmuxDataDir } from '../core/data-dir.js';
import { resolveBotsConfigFile } from '../core/config-dir.js';
import { fetchDaemonIpc } from '../core/daemon-ipc-auth.js';
import { findOnlineDaemon, type OnlineDaemonInfo } from '../utils/daemon-discovery.js';
import type { TriggerRequest, TriggerResponse } from '../services/trigger-types.js';
import { defaultRegistryPath, isDirectory, ManagerRegistry, type RegistrySession } from './registry.js';
import { syncRegistry, type DaemonSyncResult } from './sync.js';
import { renderManagerAgentsMd } from './agents-md.js';
import { realpathSync } from 'node:fs';
import { isInsideRoots, isValidUserId, UserStore, type ManagerUser } from './users.js';
import { MemoryStore, MEMORY_TOPICS, renderMemory } from './memory.js';
import { EpochStore } from './lifecycle.js';
import { RoutineStore, DIGEST_BLOCKS, parseHhMm } from './routines.js';
import { writeUserFolder } from './workspace.js';
import { spawn } from 'node:child_process';
import { ensureExecutor, isExecutorCli, removeExecutors, syncExecutors, EXECUTOR_CLIS, type ExecutorDeps } from './executors.js';
import { codeModelFor } from './commands.js';
import { isValidRoleProfileId, listRoleProfileEntries, listRoleProfiles, writeRoleProfileEntry } from '../services/role-profile-store.js';
import { humanRsiCommand } from './human-rsi.js';

const USAGE = `botmux manager — manage Codex sessions across bots (manager_bot's tool)

  list [--project P] [--cwd DIR] [--alive] [--closed-days N] [--json]
  show <ref> [--json]                 ref = session-id prefix or words from title/task
  launch --cwd DIR (--task TEXT | --task-file F) [--title T]
         [--model M] [--reasoning-effort E] [--again] [--json]
  link <ref> [--json]                 print the session's web-terminal link
  close <ref> [--json]
  watch <ref> [--note TEXT] [--chat-id oc_…]   alert the user (urgent) when it finishes / closes / needs them
  unwatch <ref>
  watches [--all] [--json]
  news …                             X (Twitter) digest, archive and live search (botmux manager news help)
  feeds …                            AINews / Hacker News / papers / GitHub Trending, one block each
  arxiv search "<words>"             search arXiv papers
  project list [--json] | project set DIR NAME | project alias NAME NICKNAME
  sync [--json]
  me                                  who you are here: workspace, persona, daily brief
  memory list | add "<fact>" [--topic T] | forget <id|words>
  digest status | run | set [--time HH:MM] [--blocks x,ainews,hn,papers,github] [--on|--off]
  users list | add <id> --contact C [--name N] [--admin] [--roots A,B] | show | remove <id> --yes
        | suspend | activate | role <id> admin|member | roots <id> --add DIR|--remove DIR | persona <id> <profile>
        | sandbox <id> on|off
  groups list | pending | add <id> --chat oc_… [--name N] [--roots A,B] [--notify u1,u2] | show | remove <id> --yes | roots | persona | notify <id> u1,u2
  audit [--actor ID] [--limit N]
  hrsi search <words> | context <topic> | state | mastery <concept-id> | plan <topic> | probe <concept-id>
       proposals [status] | reviews | approve <proposal-id> [note] | reject <proposal-id> [note]
  launch … [--cli codex|claude-code]   runs on the caller's own sandboxed executor
  (from a host terminal you act as admin; --as <user> acts for a user, --all shows everyone's)
  setup --env-file F [--executor APP_ID] [--role-cards DIR] [--role PROFILE] [--keep-executor-feishu]`;

// ─── args ────────────────────────────────────────────────────────────────────

interface Args { positional: string[]; flags: Map<string, string | true>; }

const VALUE_FLAGS = new Set(['--project', '--cwd', '--closed-days', '--task', '--task-file', '--title', '--model',
  '--reasoning-effort', '--env-file', '--executor', '--role-cards', '--role', '--note', '--chat-id',
  '--days', '--limit', '--topic', '--author', '--message', '--source', '--max', '--category',
  '--contact', '--name', '--roots', '--as', '--time', '--blocks', '--add', '--remove', '--chat', '--notify', '--cli', '--actor']);

export function parseManagerArgs(argv: readonly string[]): Args | { error: string } {
  const out: Args = { positional: [], flags: new Map() };
  for (let i = 0; i < argv.length; i++) {
    const token = argv[i]!;
    if (!token.startsWith('--')) { out.positional.push(token); continue; }
    const eq = token.indexOf('=');
    const name = eq > 0 ? token.slice(0, eq) : token;
    if (VALUE_FLAGS.has(name)) {
      const value = eq > 0 ? token.slice(eq + 1) : argv[++i];
      if (value === undefined) return { error: `${name} requires a value` };
      out.flags.set(name, value);
    } else {
      out.flags.set(name, true);
    }
  }
  return out;
}

function flag(args: Args, name: string): string | undefined {
  const v = args.flags.get(name);
  return typeof v === 'string' ? v : undefined;
}

// ─── environment ─────────────────────────────────────────────────────────────

function dataDir(): string {
  const resolved = process.env.SESSION_DATA_DIR ?? resolveBotmuxDataDir();
  process.env.SESSION_DATA_DIR = resolved;
  return resolved;
}

interface BotEntry { larkAppId: string; manager?: boolean; managerExecutor?: string; [key: string]: unknown }

function botsConfigPath(): string {
  return process.env.BOTS_CONFIG ? resolve(process.env.BOTS_CONFIG) : resolveBotsConfigFile();
}

function readBots(): BotEntry[] {
  const parsed = JSON.parse(readFileSync(botsConfigPath(), 'utf8')) as unknown;
  const list = Array.isArray(parsed) ? parsed : (parsed as { bots?: unknown })?.bots;
  if (!Array.isArray(list)) throw new Error('bots.json has no bot list');
  return list as BotEntry[];
}

function managerBot(bots: BotEntry[]): BotEntry | undefined {
  const own = process.env.BOTMUX_LARK_APP_ID;
  const managers = bots.filter(b => b.manager === true);
  return managers.find(b => b.larkAppId === own) ?? (managers.length === 1 ? managers[0] : undefined);
}

function executorId(bots: BotEntry[]): string {
  const mgr = managerBot(bots);
  if (mgr?.managerExecutor) return mgr.managerExecutor;
  const others = bots.filter(b => b.manager !== true);
  if (others.length === 1) return others[0]!.larkAppId;
  throw new Error('cannot tell which bot runs launched sessions; set managerExecutor on the manager bot in bots.json');
}

function daemonFor(larkAppId: string): OnlineDaemonInfo {
  const d = findOnlineDaemon(larkAppId, dataDir());
  if (!d) throw new Error(`bot ${larkAppId} is not online (is botmux running?)`);
  return d;
}

async function ipc(daemon: OnlineDaemonInfo, method: 'GET' | 'POST', path: string, body?: unknown): Promise<{ status: number; body: any }> {
  const response = await fetchDaemonIpc(daemon.ipcPort, path, {
    method,
    headers: body === undefined ? undefined : { 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(15_000),
  });
  return { status: response.status, body: await response.json().catch(() => ({ ok: false, error: `HTTP ${response.status}` })) };
}

function openRegistry(): ManagerRegistry {
  return new ManagerRegistry(defaultRegistryPath(dataDir()));
}

// ─── formatting ──────────────────────────────────────────────────────────────

function ago(ms: number | undefined, now = Date.now()): string {
  if (!ms) return '?';
  const s = Math.max(0, Math.round((now - ms) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

function oneLine(text: string | undefined, max = 140): string {
  if (!text) return '';
  const t = text.replace(/\s+/g, ' ').trim();
  return t.length > max ? `${t.slice(0, max - 1)}…` : t;
}

function sessionLine(s: RegistrySession): string {
  const mark = s.alive ? '●' : '○';
  const state = s.alive ? s.runtime ?? 'alive' : `closed ${ago(s.closedAt)}`;
  const label = oneLine(s.title || s.originalTask, 60) || '(untitled)';
  const parts = [`${mark} ${s.sessionId.slice(0, 8)} [${state}] ${label}`];
  if (s.originalTask && oneLine(s.originalTask, 60) !== label) parts.push(`   task: ${oneLine(s.originalTask)}`);
  if (s.latestRequest) parts.push(`   latest request (${ago(s.latestRequestAt)}): ${oneLine(s.latestRequest)}`);
  if (s.alive && s.todos) parts.push(`   todos: ${s.todos.done}/${s.todos.total}${s.todos.current ? ` — now: ${oneLine(s.todos.current, 80)}` : ''}`);
  if (s.attention) parts.push(`   ⚠ needs you: ${oneLine(s.attention)}`);
  return parts.join('\n');
}

function renderGrouped(sessions: RegistrySession[]): string {
  if (sessions.length === 0) return 'No sessions match.';
  const byProject = new Map<string, Map<string, RegistrySession[]>>();
  for (const s of sessions) {
    const project = s.project ?? '(no folder)';
    const folders = byProject.get(project) ?? new Map<string, RegistrySession[]>();
    const cwd = s.cwd ?? '(unknown folder)';
    folders.set(cwd, [...(folders.get(cwd) ?? []), s]);
    byProject.set(project, folders);
  }
  const out: string[] = [];
  for (const [project, folders] of byProject) {
    const all = [...folders.values()].flat();
    const alive = all.filter(s => s.alive).length;
    out.push(`📁 ${project} — ${alive} alive, ${all.length - alive} closed`);
    for (const [cwd, list] of folders) {
      out.push(`  ${cwd}`);
      for (const s of list) out.push(sessionLine(s).split('\n').map(l => `    ${l}`).join('\n'));
    }
  }
  return out.join('\n');
}

function syncNote(results: DaemonSyncResult[]): string {
  const failed = results.filter(r => !r.ok);
  if (results.length === 0) return '⚠ no botmux daemon is online — showing the last known registry state.';
  if (failed.length === 0) return '';
  return `⚠ could not refresh ${failed.map(f => `${f.botName ?? f.larkAppId} (${f.error})`).join(', ')} — their rows may be stale.`;
}

function print(json: boolean, value: unknown, text: string): void {
  process.stdout.write(json ? `${JSON.stringify(value, null, 2)}\n` : `${text}\n`);
}

function resolveRef(registry: ManagerRegistry, ref: string | undefined, owner?: string): RegistrySession {
  if (!ref) throw new Error('missing session reference');
  const { match, candidates } = registry.find(ref, owner);
  if (match) return match;
  if (candidates.length === 0) throw new Error(`no session matches "${ref}"`);
  throw new Error(`"${ref}" is ambiguous:\n${candidates.map(sessionLine).join('\n')}`);
}

// ─── caller (multi-user scoping) ────────────────────────────────────────────

interface Caller {
  /** The team member this command acts for (ManagerBot chat, or --as). */
  user?: ManagerUser;
  /** May see / manage everything. */
  admin: boolean;
  /** Restrict to `user`'s own sessions, watches and settings. */
  scoped: boolean;
}

function openUsers(): UserStore { return new UserStore(defaultRegistryPath(dataDir())); }

/** Registry sync where each profile's own executors stamp ownership. */
async function syncAll(registry: ManagerRegistry): Promise<DaemonSyncResult[]> {
  const users = openUsers();
  try { return await syncRegistry(registry, dataDir(), id => users.byExecutor(id)?.userId); }
  finally { users.close(); }
}

/** Run another `botmux` subcommand (start-bot / stop-bot) with this same CLI. */
function runBotmux(args: string[]): Promise<void> {
  const entry = process.argv[1];
  const [bin, argv] = entry && /cli\.(js|ts)$/.test(entry) ? [process.execPath, [entry, ...args]] : ['botmux', args];
  return new Promise((resolveRun, reject) => {
    const child = spawn(bin, argv, { stdio: ['ignore', 'pipe', 'pipe'] });
    let err = '';
    child.stderr.on('data', c => { err += String(c); });
    child.on('error', reject);
    child.on('exit', code => code === 0 ? resolveRun() : reject(new Error(`botmux ${args.join(' ')} failed: ${err.trim().split('\n').pop() ?? code}`)));
  });
}

function executorDeps(users: UserStore): ExecutorDeps {
  return {
    botsPath: botsConfigPath(),
    users,
    startBot: id => runBotmux(['start-bot', id]),
    restartBot: async id => { await runBotmux(['stop-bot', id]).catch(() => {}); await runBotmux(['start-bot', id]); },
    isOnline: id => !!findOnlineDaemon(id, dataDir()),
    sleep: ms => new Promise(res => setTimeout(res, ms)),
  };
}

function actorOf(c: Caller): string { return c.user?.userId ?? 'host-admin'; }

/**
 * Who is calling. A ManagerBot session is identified by its DM chat, which is
 * bound to exactly one registered user. A plain host terminal acts as admin
 * (optionally `--as <user>`). Any other botmux session (e.g. a coding session)
 * is refused, so one user's session can't inspect or steer another's.
 */
export function resolveCaller(args: Args, users: UserStore, env: NodeJS.ProcessEnv = process.env): Caller {
  const bots = (() => { try { return readBots(); } catch { return []; } })();
  const mgr = managerBot(bots);
  const inManager = !!mgr && env.BOTMUX_LARK_APP_ID === mgr.larkAppId && !!env.BOTMUX_CHAT_ID;
  if (inManager) {
    const user = users.byChat(env.BOTMUX_CHAT_ID!);
    if (!user) throw new Error('this ManagerBot chat is not linked to a registered user');
    const admin = user.role === 'admin';
    return { user, admin, scoped: !(admin && args.flags.has('--all')) };
  }
  if (env.BOTMUX_SESSION_ID) throw new Error('botmux manager can only be used from ManagerBot or a host terminal');
  const as = flag(args, '--as');
  if (as) {
    const user = users.get(as);
    if (!user) throw new Error(`unknown user ${as}`);
    return { user, admin: true, scoped: true };
  }
  return { admin: true, scoped: false };
}

function ownerOf(c: Caller): string | undefined { return c.scoped ? c.user?.userId : undefined; }

function needUser(c: Caller): ManagerUser {
  if (!c.user) throw new Error('this needs a user: run it from ManagerBot, or pass --as <user>');
  return c.user;
}

function needAdmin(c: Caller): void {
  if (!c.admin) throw new Error('admins only');
}

/** Re-render a user's ManagerBot folder (instructions, memory, persona). */
function refreshUserFolder(user: ManagerUser): void {
  const path = defaultRegistryPath(dataDir());
  const memory = new MemoryStore(path);
  const epochs = new EpochStore(path);
  try {
    writeUserFolder(user, { dataDir: dataDir(), managerAppId: managerBot(readBots())?.larkAppId, memory, epochs });
  } finally { memory.close(); epochs.close(); }
}

async function withCaller<T>(args: Args, fn: (c: Caller, registry: ManagerRegistry, users: UserStore) => Promise<T>): Promise<T> {
  const users = openUsers();
  const registry = openRegistry();
  try { return await fn(resolveCaller(args, users), registry, users); }
  finally { registry.close(); users.close(); }
}

// ─── commands ────────────────────────────────────────────────────────────────

async function cmdList(args: Args): Promise<number> {
  return withCaller(args, async (caller, registry) => {
    const synced = await syncAll(registry);
    const days = Number(flag(args, '--closed-days') ?? 7);
    const cwd = flag(args, '--cwd');
    const sessions = registry.list({
      owner: ownerOf(caller),
      project: flag(args, '--project'),
      cwd: cwd ? resolve(expandHome(cwd)) : undefined,
      alive: args.flags.has('--alive') ? true : undefined,
      closedSince: Number.isFinite(days) && days >= 0 ? Date.now() - days * 86_400_000 : undefined,
    });
    const note = syncNote(synced);
    print(args.flags.has('--json'), { ok: true, sync: synced, sessions }, [renderGrouped(sessions), note].filter(Boolean).join('\n\n'));
    return 0;
  });
}

async function cmdShow(args: Args): Promise<number> {
  return withCaller(args, async (caller, registry) => {
    const synced = await syncAll(registry);
    const s = resolveRef(registry, args.positional[0], ownerOf(caller));
    const text = [
      `${s.alive ? '●' : '○'} ${s.title || '(untitled)'}  [${s.alive ? s.runtime ?? 'alive' : 'closed'}]`,
      `session: ${s.sessionId}  bot: ${s.larkAppId}  cli: ${s.cliId ?? '?'}`,
      `project: ${s.project ?? '?'}  folder: ${s.cwd ?? '?'}`,
      `started: ${s.createdAt ? new Date(s.createdAt).toISOString() : '?'}  last activity: ${ago(s.lastActivityAt)}${s.closedAt ? `  closed: ${ago(s.closedAt)}` : ''}`,
      s.ownerUser ? `owner: ${s.ownerUser}` : undefined,
      s.originalTask ? `\noriginal task:\n${s.originalTask}` : undefined,
      s.latestRequest ? `\nlatest request (${ago(s.latestRequestAt)}):\n${s.latestRequest}` : undefined,
      s.latestReply ? `\nlatest reply (${ago(s.latestReplyAt)}):\n${oneLine(s.latestReply, 1200)}` : undefined,
      s.todos ? `\ntodos: ${s.todos.done}/${s.todos.total}${s.todos.current ? ` — now: ${s.todos.current}` : ''}` : undefined,
      s.attention ? `⚠ needs you: ${s.attention}` : undefined,
      syncNote(synced) || undefined,
    ].filter(Boolean).join('\n');
    print(args.flags.has('--json'), { ok: true, session: s }, text);
    return 0;
  });
}

function expandHome(p: string): string {
  return p === '~' ? homedir() : p.startsWith('~/') ? join(homedir(), p.slice(2)) : p;
}

function buildTrigger(daemon: OnlineDaemonInfo, sessionId: string, requestId: string, prompt: string, title: string, opts: { model?: string; reasoningEffort?: string }): TriggerRequest {
  return {
    source: { type: 'headless', connectorId: 'botmux-manager', requestId, receivedAt: new Date().toISOString() },
    target: { kind: 'turn', botId: daemon.larkAppId, sessionId },
    envelope: { format: 'botmux.headless.v1', sourceName: 'botmux manager', trusted: false, payload: { prompt }, rawText: prompt },
    instruction: prompt,
    presentation: { title },
    options: {
      asyncReturnSessionId: true,
      ...(opts.model ? { model: opts.model } : {}),
      ...(opts.reasoningEffort ? { reasoningEffort: opts.reasoningEffort as never } : {}),
    },
  } as TriggerRequest;
}

/** Poll the session's owner daemon until its web terminal is up, then return
 *  the writable URL. manager_bot is single-owner, so the link goes straight
 *  into the private chat reply. */
async function terminalLink(daemon: OnlineDaemonInfo, sessionId: string, timeoutMs: number): Promise<{ url?: string; error?: string }> {
  const deadline = Date.now() + timeoutMs;
  let last = 'terminal not ready yet';
  for (;;) {
    const r = await ipc(daemon, 'GET', `/api/sessions/${encodeURIComponent(sessionId)}/write-link`).catch(err => ({ status: 0, body: { error: String(err) } }));
    if (r.status === 200 && typeof r.body?.url === 'string') return { url: r.body.url };
    last = String(r.body?.error ?? `HTTP ${r.status}`);
    if (last === 'terminal_unsupported' || last === 'session_not_active' || Date.now() >= deadline) return { error: last };
    await new Promise(res => setTimeout(res, 1500));
  }
}

async function cmdLaunch(args: Args): Promise<number> {
  const json = args.flags.has('--json');
  const rawCwd = flag(args, '--cwd');
  if (!rawCwd) throw new Error('--cwd is required');
  const cwd = resolve(expandHome(rawCwd));
  if (!isDirectory(cwd)) throw new Error(`folder does not exist: ${cwd}`);
  const taskFile = flag(args, '--task-file');
  const task = (taskFile ? readFileSync(taskFile, 'utf8') : flag(args, '--task') ?? '').trim();
  if (!task) throw new Error('--task (or --task-file) is required');
  const title = (flag(args, '--title') ?? task.split('\n')[0]!).trim().slice(0, 80);

  const bots = readBots();
  return withCaller(args, async (caller, registry, users) => {
    // Profiles run on their own sandboxed executor; the host admin (and
    // profiles with sandbox off) use the shared executor.
    const cli = flag(args, '--cli') ?? caller.user?.settings.defaultCli ?? 'antigravity';
    let executor: OnlineDaemonInfo;
    if (caller.user && caller.user.settings.sandbox !== false) {
      if (!isExecutorCli(cli)) throw new Error(`--cli must be one of ${EXECUTOR_CLIS.join(', ')}`);
      executor = daemonFor(await ensureExecutor(caller.user, cli, executorDeps(users)));
    } else {
      executor = daemonFor(executorId(bots));
      if (flag(args, '--cli') && executor.cliId && executor.cliId !== cli) throw new Error(`the shared executor runs ${executor.cliId}, not ${cli}`);
    }
    // A user's sessions may only run inside that user's workspace folders.
    if (caller.user) {
      const real = (p: string) => { try { return realpathSync(p); } catch { return resolve(p); } };
      if (!isInsideRoots(real(cwd), caller.user.roots.map(real))) {
        throw new Error(`${cwd} is outside ${caller.user.name}'s workspace (${caller.user.roots.join(', ') || 'none'}); ask an admin to add it`);
      }
    }
    await syncAll(registry);
    const { project } = registry.resolveProject(cwd);
    const aliveHere = registry.list({ cwd, alive: true, owner: ownerOf(caller) });
    // Guard against an accidental double launch (e.g. a retried command).
    const duplicate = aliveHere.find(s => s.originalTask === task && s.createdAt && Date.now() - s.createdAt < 10 * 60_000);
    if (duplicate && !args.flags.has('--again')) {
      throw new Error(`an identical task was launched ${ago(duplicate.createdAt)} in this folder (session ${duplicate.sessionId.slice(0, 8)}); pass --again to launch another`);
    }

    // No --model: the profile's default for this CLI (`/model code …`).
    const preferred = flag(args, '--model') ? undefined : codeModelFor(caller.user, executor.cliId ?? cli);
    const model = flag(args, '--model') ?? preferred?.model;
    const reasoningEffort = flag(args, '--reasoning-effort') ?? preferred?.effort;
    const created = await ipc(executor, 'POST', '/api/headless/sessions', {
      title, workingDir: cwd,
      ...(model ? { model } : {}),
      ...(reasoningEffort ? { reasoningEffort } : {}),
    });
    if (!created.body?.ok) throw new Error(`could not create session: ${created.body?.error ?? `HTTP ${created.status}`}`);
    const sessionId = String(created.body.sessionId);
    const headlessId = String(created.body.headlessId);
    registry.recordLaunch({
      sessionId, larkAppId: executor.larkAppId, cliId: executor.cliId, cwd, title, task,
      launchedBy: caller.user ? `user:${caller.user.userId}` : 'cli',
      ownerUser: caller.user?.userId,
    });
    const trigger = await ipc(executor, 'POST', '/api/trigger', buildTrigger(executor, sessionId, headlessId, task, title, {
      model, reasoningEffort,
    }));
    const triggered = trigger.body as TriggerResponse & { ok?: boolean };
    if (!triggered?.ok) throw new Error(`session ${sessionId.slice(0, 8)} created but the task was not delivered: ${triggered?.error ?? `HTTP ${trigger.status}`}`);

    const link = await terminalLink(executor, sessionId, 90_000);

    const others = aliveHere.filter(s => s.sessionId !== sessionId);
    const text = [
      `✅ launched ${sessionId.slice(0, 8)} "${title}"`,
      `project: ${project}  folder: ${cwd}`,
      link.url ? `web terminal: ${link.url}` : `⚠ no terminal link yet (${link.error}); retry with: botmux manager link ${sessionId.slice(0, 8)}`,
      others.length
        ? `\nAlready alive in this folder (${others.length}):\n${others.map(sessionLine).join('\n')}`
        : '\nNo other alive sessions in this folder.',
    ].join('\n');
    registry.audit(actorOf(caller), 'launch', sessionId, `${executor.larkAppId} ${cwd} — ${title}`);
    print(json, { ok: true, sessionId, project, cwd, title, executor: executor.larkAppId, terminalUrl: link.url, linkError: link.error, aliveInFolder: others }, text);
    return 0;
  });
}

async function cmdLink(args: Args): Promise<number> {
  return withCaller(args, async (caller, registry) => {
    await syncAll(registry);
    const s = resolveRef(registry, args.positional[0], ownerOf(caller));
    if (!s.alive) throw new Error(`session ${s.sessionId.slice(0, 8)} is closed; it has no terminal`);
    const link = await terminalLink(daemonFor(s.larkAppId), s.sessionId, 30_000);
    if (!link.url) throw new Error(`no terminal link for ${s.sessionId.slice(0, 8)}: ${link.error}`);
    registry.audit(actorOf(caller), 'link', s.sessionId);
    print(args.flags.has('--json'), { ok: true, sessionId: s.sessionId, terminalUrl: link.url }, `web terminal for ${s.sessionId.slice(0, 8)} "${s.title ?? ''}": ${link.url}`);
    return 0;
  });
}

async function cmdClose(args: Args): Promise<number> {
  return withCaller(args, async (caller, registry) => {
    await syncAll(registry);
    const s = resolveRef(registry, args.positional[0], ownerOf(caller));
    if (!s.alive) {
      print(args.flags.has('--json'), { ok: true, sessionId: s.sessionId, alreadyClosed: true }, `${s.sessionId.slice(0, 8)} is already closed.`);
      return 0;
    }
    const r = await ipc(daemonFor(s.larkAppId), 'POST', `/api/sessions/${encodeURIComponent(s.sessionId)}/close`, {});
    if (!r.body?.ok) throw new Error(`close failed: ${r.body?.error ?? `HTTP ${r.status}`}`);
    registry.markClosed(s.sessionId);
    registry.audit(actorOf(caller), 'close', s.sessionId, s.title);
    print(args.flags.has('--json'), { ok: true, sessionId: s.sessionId }, `closed ${s.sessionId.slice(0, 8)} "${s.title ?? ''}".`);
    return 0;
  });
}

async function cmdWatch(args: Args): Promise<number> {
  const mgr = managerBot(readBots());
  if (!mgr) throw new Error('no manager bot configured (manager: true in bots.json)');
  return withCaller(args, async (caller, registry) => {
    const user = needUser(caller);
    if (!user.dmChatId) throw new Error(`${user.name} has not messaged ManagerBot yet, so there is no chat to alert`);
    await syncAll(registry);
    const s = resolveRef(registry, args.positional[0], ownerOf(caller));
    if (!s.alive) throw new Error(`session ${s.sessionId.slice(0, 8)} is already closed`);
    registry.addWatch({ watchId: randomUUID(), sessionId: s.sessionId, managerAppId: mgr.larkAppId, chatId: user.dmChatId, note: flag(args, '--note'), userId: user.userId });
    registry.audit(actorOf(caller), 'watch', s.sessionId);
    const now = s.runtime === 'working' || s.runtime === 'starting' || s.runtime === 'analyzing'
      ? 'it is working now'
      : `it is ${s.runtime ?? 'idle'} now — the alert fires after its next finished turn`;
    print(args.flags.has('--json'), { ok: true, sessionId: s.sessionId, runtime: s.runtime },
      `👁 watching ${s.sessionId.slice(0, 8)} "${s.title ?? ''}" (${now}). ${user.name} will get an urgent alert when it finishes, closes, or needs them.`);
    return 0;
  });
}

async function cmdUnwatch(args: Args): Promise<number> {
  return withCaller(args, async (caller, registry) => {
    const s = resolveRef(registry, args.positional[0], ownerOf(caller));
    const n = registry.cancelWatch(s.sessionId);
    print(args.flags.has('--json'), { ok: true, cancelled: n }, n ? `stopped watching ${s.sessionId.slice(0, 8)}.` : `${s.sessionId.slice(0, 8)} was not being watched.`);
    return 0;
  });
}

async function cmdWatches(args: Args): Promise<number> {
  return withCaller(args, async (caller, registry) => {
    const owner = ownerOf(caller);
    const watches = registry.listWatches(args.flags.has('--all') ? undefined : 'active').filter(w => !owner || w.userId === owner);
    const text = watches.length === 0 ? 'No active watches.' : watches.map(w => {
      const s = registry.get(w.sessionId);
      const head = `${w.status === 'active' ? '👁' : w.status === 'fired' ? '🔔' : '·'} ${w.sessionId.slice(0, 8)} "${s?.title ?? ''}" — ${w.status}${w.firedKind ? ` (${w.firedKind}, ${ago(w.firedAt)})` : ` since ${ago(w.createdAt)}`}${owner ? '' : ` [${w.userId ?? '?'}]`}`;
      return [head, w.note ? `   note: ${w.note}` : undefined, w.delivery ? `   delivery: ${w.delivery}` : undefined].filter(Boolean).join('\n');
    }).join('\n');
    print(args.flags.has('--json'), { ok: true, watches }, text);
    return 0;
  });
}

async function cmdProject(args: Args): Promise<number> {
  const sub = args.positional[0] ?? 'list';
  return withCaller(args, async (caller, registry) => {
    if (sub === 'list') {
      await syncAll(registry);
      const projects = registry.listProjects(ownerOf(caller));
      const text = projects.length === 0 ? 'No projects yet.' : projects.map(p =>
        `📁 ${p.project}${p.aliases.length ? ` (aka ${p.aliases.join(', ')})` : ''} — ${p.alive} alive, ${p.closed} closed, last activity ${ago(p.lastActivityAt)}\n${p.folders.map(f => `    ${f}`).join('\n')}`).join('\n');
      print(args.flags.has('--json'), { ok: true, projects }, text);
      return 0;
    }
    if (sub === 'set') {
      const [, dir, name] = args.positional;
      if (!dir || !name) throw new Error('usage: botmux manager project set DIR NAME');
      registry.setProject(resolve(expandHome(dir)), name);
      print(args.flags.has('--json'), { ok: true }, `folder ${resolve(expandHome(dir))} → project ${name}`);
      return 0;
    }
    if (sub === 'alias') {
      const [, name, nick] = args.positional;
      if (!name || !nick) throw new Error('usage: botmux manager project alias NAME NICKNAME');
      registry.addAlias(registry.canonicalProject(name) ?? name, nick);
      print(args.flags.has('--json'), { ok: true }, `"${nick}" now refers to project ${registry.canonicalProject(name) ?? name}`);
      return 0;
    }
    throw new Error(`unknown project subcommand: ${sub}`);
  });
}

// ─── users / me / memory / digest / persona ─────────────────────────────────

function userLine(u: ManagerUser): string {
  const digest = u.settings.digest;
  return [
    `${u.status === 'active' ? '●' : '○'} ${u.userId} (${u.name}) — ${u.kind === 'group' ? 'group' : u.role}${u.status === 'suspended' ? ', suspended' : ''}, team ${u.team}`,
    u.kind === 'group'
      ? `   chat: ${u.dmChatId}${u.settings.notify?.length ? `  alerts buzz: ${u.settings.notify.join(', ')}` : ''}`
      : `   contact: ${u.contact}${u.dmChatId ? `  dm: ${u.dmChatId}` : '  (has not messaged ManagerBot yet)'}`,
    `   executors: ${Object.entries(u.settings.executors ?? {}).map(([c, a]) => `${c}=${a}`).join(', ') || '(none yet)'}${u.settings.sandbox === false ? '  [sandbox off: uses the shared executor]' : ''}`,
    `   workspace: ${u.roots.join(', ') || '(none)'}`,
    `   persona: ${u.settings.persona ?? '(bot default)'}  daily brief: ${digest?.enabled ? `on at ${digest.time} [${digest.blocks.join(', ')}]` : 'off'}`,
  ].join('\n');
}

async function cmdUsers(args: Args): Promise<number> {
  const sub = args.positional.shift() ?? 'list';
  const json = args.flags.has('--json');
  return withCaller(args, async (caller, _registry, users) => {
    needAdmin(caller);
    if (sub === 'list') {
      const all = users.list().filter(u => u.kind === 'user');
      print(json, { ok: true, users: all }, all.length ? all.map(userLine).join('\n') : 'No users yet. Add one: botmux manager users add <id> --contact <email|phone|on_…>');
      return 0;
    }
    const id = args.positional[0];
    if (!id) throw new Error(`usage: botmux manager users ${sub} <user-id> …`);
    if (sub === 'add') {
      const contact = flag(args, '--contact');
      if (!contact) throw new Error('--contact <email|phone|on_…|ou_…> is required');
      if (!isValidUserId(id)) throw new Error('user id: lowercase letters, digits, _ or -, 2–32 chars, starting with a letter');
      const roots = flag(args, '--roots')?.split(',').map(r => resolve(expandHome(r.trim()))).filter(Boolean);
      const user = users.add({ userId: id, name: flag(args, '--name'), contact, role: args.flags.has('--admin') ? 'admin' : 'member', roots });
      refreshUserFolder(user);
      _registry.audit(actorOf(caller), 'users.add', id, contact);
      print(json, { ok: true, user }, `added\n${userLine(user)}\nThey can now DM ManagerBot; their first message links their chat.`);
      return 0;
    }
    const user = users.get(id);
    if (!user) throw new Error(`unknown user ${id}`);
    let next = user;
    if (sub === 'show') { print(json, { ok: true, user }, userLine(user)); return 0; }
    else if (sub === 'remove') {
      if (!args.flags.has('--yes')) throw new Error(`this removes ${id}'s registration (their memory and history stay on disk); re-run with --yes`);
      await dropProfile(user, users);
      _registry.audit(actorOf(caller), 'users.remove', id);
      print(json, { ok: true }, `removed ${id}. Their ManagerBot chat is refused from now on; their executors were stopped.`);
      return 0;
    }
    else if (sub === 'suspend') next = users.update(id, { status: 'suspended' });
    else if (sub === 'activate') next = users.update(id, { status: 'active' });
    else if (sub === 'role') {
      const role = args.positional[1];
      if (role !== 'admin' && role !== 'member') throw new Error('usage: botmux manager users role <id> admin|member');
      next = users.update(id, { role });
    } else if (sub === 'roots') {
      const add = flag(args, '--add'); const remove = flag(args, '--remove');
      if (!add && !remove) throw new Error('usage: botmux manager users roots <id> --add DIR | --remove DIR');
      let roots = [...user.roots];
      if (add) roots = [...new Set([...roots, resolve(expandHome(add))])];
      if (remove) roots = roots.filter(r => r !== resolve(expandHome(remove)));
      next = users.update(id, { roots });
      if (next.settings.sandbox !== false) await syncExecutors(next, executorDeps(users));
    } else if (sub === 'sandbox') {
      const mode = args.positional[1];
      if (mode !== 'on' && mode !== 'off') throw new Error('usage: botmux manager users sandbox <id> on|off');
      next = users.update(id, { settings: { ...user.settings, sandbox: mode === 'on' } });
    } else if (sub === 'notify') {
      if (user.kind !== 'group') throw new Error('notify is for groups: who gets buzzed for the group\'s watch alerts');
      const ids = (args.positional[1] ?? '').split(',').map(x => x.trim()).filter(Boolean);
      for (const m of ids) if (!users.get(m)) throw new Error(`unknown user ${m}`);
      next = users.update(id, { settings: { ...user.settings, notify: ids } });
    } else if (sub === 'persona') {
      const profile = args.positional[1];
      if (!profile) throw new Error('usage: botmux manager users persona <id> <role-profile>');
      next = users.update(id, { settings: { ...user.settings, persona: profile === 'default' ? undefined : profile } });
    } else throw new Error(`unknown ${user.kind === 'group' ? 'groups' : 'users'} subcommand: ${sub}`);
    refreshUserFolder(next);
    _registry.audit(actorOf(caller), `users.${sub}`, id, args.positional.slice(1).join(' ') || undefined);
    print(json, { ok: true, user: next }, userLine(next));
    return 0;
  });
}

/** Unregister a profile: stop + remove its executors, unbind a group chat, delete the row. */
async function dropProfile(user: ManagerUser, users: UserStore): Promise<void> {
  // Stop first: `stop-bot` only knows bots still listed in bots.json.
  for (const appId of Object.values(user.settings.executors ?? {})) await runBotmux(['stop-bot', appId]).catch(() => {});
  await removeExecutors(user, botsConfigPath());
  if (user.kind === 'group' && user.dmChatId) await bindChatOnManager(user.dmChatId, undefined).catch(() => {});
  users.remove(user.userId);
}

/** Bind (or with no folder, unbind) a chat to a folder on the manager daemon (also opens talk to the whole group). */
async function bindChatOnManager(chatId: string, folder: string | undefined): Promise<void> {
  const mgr = managerBot(readBots());
  if (!mgr) throw new Error('no manager bot configured');
  const daemon = daemonFor(mgr.larkAppId);
  // PUT/DELETE /api/oncall/:chatId on the manager daemon (ipc() only speaks GET/POST).
  const response = await fetchDaemonIpc(daemon.ipcPort, `/api/oncall/${encodeURIComponent(chatId)}`, {
    method: folder ? 'PUT' : 'DELETE',
    headers: { 'content-type': 'application/json' },
    body: folder ? JSON.stringify({ workingDir: folder }) : undefined,
    signal: AbortSignal.timeout(15_000),
  });
  const body = await response.json().catch(() => ({})) as { ok?: boolean; error?: string; reason?: string };
  if (!body.ok) throw new Error(`could not ${folder ? 'bind' : 'unbind'} chat ${chatId}: ${body.error ?? body.reason ?? `HTTP ${response.status}`}`);
}

async function cmdGroups(args: Args): Promise<number> {
  const sub = args.positional[0] ?? 'list';
  const json = args.flags.has('--json');
  if (sub !== 'add' && sub !== 'list' && sub !== 'pending') {
    // show / remove / suspend / activate / roots / persona / notify / sandbox: same as users.
    return cmdUsers(args);
  }
  return withCaller(args, async (caller, registry, users) => {
    needAdmin(caller);
    if (sub === 'list') {
      const groups = users.list().filter(u => u.kind === 'group');
      print(json, { ok: true, groups }, groups.length ? groups.map(userLine).join('\n') : 'No groups yet. See `botmux manager groups pending` for chats that asked.');
      return 0;
    }
    if (sub === 'pending') {
      const pending = users.pendingChats();
      print(json, { ok: true, pending }, pending.length
        ? pending.map(p => `${p.chatId}  ${p.name ?? '(unnamed)'}  last asked ${ago(p.lastSeen)}`).join('\n')
        : 'No unregistered group has asked yet.');
      return 0;
    }
    const id = args.positional[1];
    const chatId = flag(args, '--chat');
    if (!id || !chatId) throw new Error('usage: botmux manager groups add <group-id> --chat oc_… [--name N] [--roots A,B] [--notify user1,user2]');
    if (!isValidUserId(id)) throw new Error('group id: lowercase letters, digits, _ or -, 2–32 chars, starting with a letter');
    const name = flag(args, '--name') ?? users.pendingChats().find(p => p.chatId === chatId)?.name;
    const roots = flag(args, '--roots')?.split(',').map(r => resolve(expandHome(r.trim()))).filter(Boolean);
    let group = users.addGroup({ groupId: id, chatId, name, roots });
    const notify = flag(args, '--notify')?.split(',').map(x => x.trim()).filter(Boolean);
    if (notify?.length) group = users.update(id, { settings: { ...group.settings, notify } });
    refreshUserFolder(group);
    await bindChatOnManager(chatId, (await import('./users.js')).userFolder(group));
    registry.audit(actorOf(caller), 'groups.add', id, chatId);
    print(json, { ok: true, group }, `registered\n${userLine(group)}\nEveryone in this group can now talk to ManagerBot there; it's one shared profile.`);
    return 0;
  });
}

async function cmdAudit(args: Args): Promise<number> {
  return withCaller(args, async (caller, registry) => {
    const actor = caller.scoped ? caller.user?.userId : flag(args, '--actor');
    const rows = registry.auditLog({ actor, limit: Number(flag(args, '--limit') ?? 50) });
    print(args.flags.has('--json'), { ok: true, audit: rows }, rows.length
      ? rows.map(r => `${new Date(r.at).toISOString().slice(0, 16)} ${r.actor} ${r.action}${r.target ? ` ${r.target}` : ''}${r.detail ? ` — ${r.detail}` : ''}${r.ok ? '' : ' (failed)'}`).join('\n')
      : 'Nothing audited yet.');
    return 0;
  });
}

async function cmdMe(args: Args): Promise<number> {
  return withCaller(args, async (caller) => {
    const user = needUser(caller);
    const memory = new MemoryStore(defaultRegistryPath(dataDir()));
    try {
      print(args.flags.has('--json'), { ok: true, user, memories: memory.list(user.userId).length },
        `${userLine(user)}\n   memories: ${memory.list(user.userId).length}`);
    } finally { memory.close(); }
    return 0;
  });
}

async function cmdMemory(args: Args): Promise<number> {
  const sub = args.positional.shift() ?? 'list';
  return withCaller(args, async (caller) => {
    const user = needUser(caller);
    const memory = new MemoryStore(defaultRegistryPath(dataDir()));
    try {
      const json = args.flags.has('--json');
      if (sub === 'list') {
        const topic = flag(args, '--topic');
        const entries = memory.list(user.userId, topic && (MEMORY_TOPICS as readonly string[]).includes(topic) ? topic as never : undefined);
        print(json, { ok: true, memories: entries }, renderMemory(entries));
        return 0;
      }
      if (sub === 'add') {
        const text = args.positional.join(' ').trim();
        if (!text) throw new Error('usage: botmux manager memory add "<fact>" [--topic ' + MEMORY_TOPICS.join('|') + ']');
        const entry = memory.add(user.userId, flag(args, '--topic') ?? 'about', text, 'user');
        refreshUserFolder(user);
        print(json, { ok: true, memory: entry }, `remembered [${entry.memId}] (${entry.topic}): ${entry.text}`);
        return 0;
      }
      if (sub === 'forget') {
        const ref = args.positional.join(' ').trim();
        if (!ref) throw new Error('usage: botmux manager memory forget <id or words>');
        const n = memory.forget(user.userId, ref);
        refreshUserFolder(user);
        print(json, { ok: true, forgotten: n }, n ? `forgot ${n} memor${n === 1 ? 'y' : 'ies'}.` : `nothing matched "${ref}".`);
        return 0;
      }
      throw new Error(`unknown memory subcommand: ${sub}`);
    } finally { memory.close(); }
  });
}

async function cmdHumanRsi(args: Args): Promise<number> {
  return withCaller(args, async (caller) => {
    const user = needUser(caller);
    const command = args.positional.shift() ?? 'state';
    const commandArgs = [...args.positional];
    const note = flag(args, '--note');
    if (note && (command === 'approve' || command === 'reject')) commandArgs.push(note);
    const result = await humanRsiCommand(command, commandArgs, user.userId, { dataDir: dataDir() });
    const json = args.flags.has('--json');
    print(json, { ok: true, humanRsi: result }, json ? '' : JSON.stringify(result, null, 2));
    return 0;
  });
}

async function cmdDigest(args: Args): Promise<number> {
  const sub = args.positional.shift() ?? 'status';
  return withCaller(args, async (caller, _registry, users) => {
    const user = needUser(caller);
    const routines = new RoutineStore(defaultRegistryPath(dataDir()));
    try {
      const json = args.flags.has('--json');
      if (sub === 'run') {
        if (!user.dmChatId) throw new Error(`${user.name} has not messaged ManagerBot yet`);
        routines.request(user.userId, 'digest');
        print(json, { ok: true }, 'queued: the brief will arrive in a few minutes, as separate messages.');
        return 0;
      }
      if (sub === 'set') {
        const cur = user.settings.digest ?? { enabled: false, time: '09:00', blocks: [...DIGEST_BLOCKS] };
        const time = flag(args, '--time') ?? cur.time;
        parseHhMm(time);
        const blocks = flag(args, '--blocks')?.split(',').map(b => b.trim()).filter(Boolean) ?? cur.blocks;
        const bad = blocks.filter(b => !(DIGEST_BLOCKS as readonly string[]).includes(b));
        if (bad.length) throw new Error(`unknown block(s): ${bad.join(', ')}; choose from ${DIGEST_BLOCKS.join(', ')}`);
        const enabled = args.flags.has('--off') ? false : args.flags.has('--on') ? true : cur.enabled;
        const next = users.update(user.userId, { settings: { ...user.settings, digest: { enabled, time, blocks } } });
        print(json, { ok: true, digest: next.settings.digest }, `daily brief ${enabled ? `on at ${time}` : 'off'} — blocks: ${blocks.join(', ')}`);
        return 0;
      }
      const recent = routines.recent(user.userId);
      const d = user.settings.digest;
      print(json, { ok: true, digest: d, recent }, [
        `daily brief: ${d?.enabled ? `on at ${d.time} [${d.blocks.join(', ')}]` : 'off'}`,
        ...recent.map(r => `   ${new Date(r.at).toISOString().slice(0, 16)} ${r.runKey} ${r.status}${r.detail ? ` — ${r.detail}` : ''}`),
      ].join('\n'));
      return 0;
    } finally { routines.close(); }
  });
}

async function cmdSync(args: Args): Promise<number> {
  const registry = openRegistry();
  try {
    const results = await syncAll(registry);
    print(args.flags.has('--json'), { ok: true, results }, results.map(r => `${r.ok ? '✓' : '✗'} ${r.botName ?? r.larkAppId}${r.manager ? ' (manager, skipped)' : ''}${r.ok ? ` ${r.sessions ?? 0} sessions${r.missing ? `, ${r.missing} gone` : ''}` : ` ${r.error}`}`).join('\n') || 'no daemon online');
    return results.every(r => r.ok) ? 0 : 1;
  } finally { registry.close(); }
}

// ─── setup ───────────────────────────────────────────────────────────────────

export function parseEnvFile(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split('\n')) {
    const m = line.match(/^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/);
    if (!m) continue;
    let value = m[2]!;
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) value = value.slice(1, -1);
    out[m[1]!] = value;
  }
  return out;
}

export function managerWorkspaceDir(): string {
  return join(homedir(), '.botmux', 'manager', 'workspace');
}

async function cmdSetup(args: Args): Promise<number> {
  const envFile = flag(args, '--env-file');
  if (!envFile) throw new Error('--env-file is required (it must define MANAGER_APP_ID and MANAGER_APP_SECRET)');
  const env = parseEnvFile(readFileSync(envFile, 'utf8'));
  const appId = env.MANAGER_APP_ID?.trim();
  const secret = env.MANAGER_APP_SECRET?.trim();
  if (!appId || !secret) throw new Error(`${envFile} must define MANAGER_APP_ID and MANAGER_APP_SECRET`);

  const path = botsConfigPath();
  const raw = JSON.parse(readFileSync(path, 'utf8')) as unknown;
  const bots = (Array.isArray(raw) ? raw : (raw as { bots?: BotEntry[] }).bots) as BotEntry[] | undefined;
  if (!Array.isArray(bots)) throw new Error('bots.json has no bot list');
  const executorAppId = flag(args, '--executor')
    ?? (() => {
      const others = bots.filter(b => b.larkAppId !== appId && b.manager !== true);
      if (others.length !== 1) throw new Error('pass --executor <appId>: cannot pick the executor bot automatically');
      return others[0]!.larkAppId;
    })();
  const executor = bots.find(b => b.larkAppId === executorAppId);
  if (!executor) throw new Error(`executor ${executorAppId} is not in bots.json`);
  if (executorAppId === appId) throw new Error('the manager bot and the executor must be different bots');

  const workspace = managerWorkspaceDir();
  mkdirSync(workspace, { recursive: true, mode: 0o700 });
  writeFileSync(join(workspace, 'AGENTS.md'), renderManagerAgentsMd());
  const roles = installRoleCards(dataDir(), appId, resolve(flag(args, '--role-cards') ?? 'role_cards'), flag(args, '--role'));

  const backup = `${path}.bak-${new Date().toISOString().replace(/[:.]/g, '-')}`;
  copyFileSync(path, backup);
  let mgr = bots.find(b => b.larkAppId === appId);
  if (!mgr) {
    mgr = { larkAppId: appId };
    bots.push(mgr);
  }
  Object.assign(mgr, {
    larkAppSecret: secret,
    cliId: 'antigravity',
    defaultWorkingDir: workspace,
    ...(Array.isArray(executor.allowedUsers) && mgr.allowedUsers === undefined ? { allowedUsers: executor.allowedUsers } : {}),
    // Manager replies use the unified Lark card so users see rendered
    // markdown, progress and the final answer instead of a raw PTY screen.
    replyCardMode: 'unified',
    // Manager follows MikuDance-Byte: publish only the settled result card.
    // Live PTY/status cards remain opt-in through an explicit /card request.
    disableStreamingCard: true,
    hiddenStreamingCardButtons: ['terminal'],
    // manager_bot is a chat bot only; don't enable the VC meeting agent by default.
    ...(mgr.vcMeetingAgent === undefined ? { vcMeetingAgent: { enabled: false } } : {}),
    manager: true,
    managerExecutor: executorAppId,
  });
  // The executor must never talk to the user in Feishu: run it core-only.
  if (!args.flags.has('--keep-executor-feishu')) executor.apiOnly = true;
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, `${JSON.stringify(raw, null, 2)}\n`, { mode: 0o600 });

  process.stdout.write([
    `✓ manager bot ${appId} → cwd ${workspace} (AGENTS.md written)`,
    `✓ role profiles for the manager: ${roles.installed.join(', ') || '(none)'}${roles.skipped.length ? ` — skipped: ${roles.skipped.join(', ')}` : ''}`,
    roles.active ? `✓ active role: ${roles.active} (switch per chat in Dashboard → role profiles, or re-run setup --role)` : '· active role unchanged',
    `✓ executor ${executorAppId}${executor.apiOnly ? ' set to apiOnly (no Feishu connection)' : ' keeps its Feishu connection'}`,
    `✓ bots.json updated (backup: ${backup})`,
    'Next: bun run build && bun run daemon:restart',
  ].join('\n') + '\n');
  return 0;
}

/**
 * Install every card in `dir` as a botmux role profile for the manager bot, and
 * make `activeId` (if given, or `default` when the bot has no role yet) its
 * bot-wide role. A card's profile id is its file name when that is a valid id;
 * otherwise the id of an existing profile holding the same text (e.g. 夏目.txt
 * → natsume); otherwise it is skipped.
 */
export function installRoleCards(dir: string, larkAppId: string, source: string, activeId?: string): { installed: string[]; skipped: string[]; active?: string } {
  const installed: string[] = [];
  const skipped: string[] = [];
  if (!existsSync(source)) return { installed, skipped: [`${source} (missing)`] };
  const existing = listRoleProfiles(dir).flatMap(p => listRoleProfileEntries(dir, p.profileId));
  const contents = new Map<string, string>();
  for (const file of readdirSync(source).sort()) {
    const content = readFileSync(join(source, file), 'utf8').trim();
    if (!content) continue;
    const stem = file.replace(/\.[^.]+$/, '');
    const id = isValidRoleProfileId(stem) ? stem : existing.find(e => e.content.trim() === content)?.profileId;
    if (!id) { skipped.push(`${file} (rename to an ASCII name)`); continue; }
    writeRoleProfileEntry(dir, id, larkAppId, content);
    contents.set(id, content);
    installed.push(id);
  }
  const rolePath = join(dir, 'team-roles', `${larkAppId}.md`);
  const target = activeId ?? (existsSync(rolePath) ? undefined : 'default');
  if (target) {
    const content = contents.get(target);
    if (!content) throw new Error(`role "${target}" is not one of: ${installed.join(', ')}`);
    mkdirSync(dirname(rolePath), { recursive: true });
    writeFileSync(rolePath, `${content}\n`);
  }
  return { installed, skipped, active: target };
}

// ─── entry ───────────────────────────────────────────────────────────────────

export async function cmdManager(argv: readonly string[]): Promise<number> {
  const sub = argv[0];
  if (!sub || sub === 'help' || sub === '--help' || sub === '-h') {
    process.stdout.write(`${USAGE}\n`);
    return 0;
  }
  const args = parseManagerArgs(argv.slice(1));
  const json = argv.includes('--json');
  if ('error' in args) {
    process.stderr.write(`botmux manager: ${args.error}\n`);
    return 2;
  }
  try {
    switch (sub) {
      case 'list': case 'ls': return await cmdList(args);
      case 'show': return await cmdShow(args);
      case 'launch': return await cmdLaunch(args);
      case 'link': return await cmdLink(args);
      case 'close': return await cmdClose(args);
      case 'watch': return await cmdWatch(args);
      case 'unwatch': return await cmdUnwatch(args);
      case 'watches': return await cmdWatches(args);
      case 'news': {
        const { cmdNews } = await import('./news-cli.js');
        return await cmdNews(args, dataDir());
      }
      case 'feeds':
      case 'arxiv': {
        const { cmdSources } = await import('./news-cli.js');
        return await cmdSources(sub, args, dataDir());
      }
      case 'project': case 'projects': return await cmdProject(args);
      case 'users': return await cmdUsers(args);
      case 'groups': return await cmdGroups(args);
      case 'audit': return await cmdAudit(args);
      case 'me': return await cmdMe(args);
      case 'memory': return await cmdMemory(args);
      case 'hrsi': case 'human-rsi': case 'learning': return await cmdHumanRsi(args);
      case 'digest': return await cmdDigest(args);
      case 'sync': return await cmdSync(args);
      case 'setup': return await cmdSetup(args);
      default:
        process.stderr.write(`botmux manager: unknown subcommand ${sub}\n\n${USAGE}\n`);
        return 2;
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    if (json) process.stdout.write(`${JSON.stringify({ ok: false, error: message })}\n`);
    else process.stderr.write(`botmux manager: ${message}\n`);
    return 1;
  }
}
