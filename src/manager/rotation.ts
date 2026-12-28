// Drives ManagerBot session lifecycles from the manager daemon's tick. Each
// user is handled independently: own epoch, own lock, own memory, own handoff.
// Curation jobs are globally capped so many expiring sessions can't pile up.
import type { AgentRunner } from './agent-runner.js';
import { curate, renderHandoff, toMemoryOps } from './curator.js';
import { decide, DEFAULT_RETENTION, readConversation, turnStats, type ConvMessage, type Epoch, type EpochStore, type RetentionConfig } from './lifecycle.js';
import type { MemoryStore } from './memory.js';
import type { ManagerUser, UserStore } from './users.js';
import { userFolder } from './users.js';
import { curateHumanRsi } from './human-rsi.js';

export interface ObservedSession {
  sessionId: string;
  chatId: string;
  /** Queue key: chat id (chat scope) or topic root message id (thread scope). */
  anchor?: string;
  createdAt: number;
  /** A turn is in progress (or starting). */
  busy: boolean;
}

export interface RotationDeps {
  dataDir: string;
  users: UserStore;
  memory: MemoryStore;
  epochs: EpochStore;
  runAgent: AgentRunner;
  /** Rewrite the user's folder (instructions now include memory + handoff). */
  writeFolder(user: ManagerUser): void;
  /** Close a live ManagerBot session; true when botmux confirmed it. */
  closeSession(sessionId: string): Promise<boolean>;
  /** Is this session still busy right now (fresh check before closing)? */
  isBusy(sessionId: string): boolean;
  /** Tell the chat a requested fresh conversation (/new) is ready. */
  notifyRotated?(user: ManagerUser, epoch: Epoch): Promise<void>;
  config?: RetentionConfig;
  /** Optional Human-RSI evidence sink. Set HRSI_ENABLED=1 or this field to enable. */
  humanRsi?: { enabled?: boolean; dbPath?: string };
  now(): number;
  log(message: string): void;
}

/** After this many failed curations a due session is closed with a code-only handoff. */
export const MAX_CURATION_ATTEMPTS = 5;
const MAX_CONCURRENT_JOBS = 2;

const busyUsers = new Set<string>();
let runningJobs = 0;

function codeOnlyHandoff(conv: ConvMessage[], endedAt: number): string {
  return renderHandoff({ summary: '', focus: '', open_items: [], commitments: [] }, conv, endedAt);
}

async function curateEpoch(epoch: Epoch, user: ManagerUser, deps: RotationDeps, closeAfter: boolean): Promise<void> {
  const conv = readConversation(deps.dataDir, epoch.anchor, epoch.sessionId, epoch.startedAt);
  const fresh = conv.filter(m => m.at > epoch.curatedUntil);
  const endedAt = conv.at(-1)?.at ?? deps.now();
  let handoff: string;
  if (fresh.length === 0) {
    handoff = deps.epochs.handoff(user.userId)?.content ?? codeOnlyHandoff(conv, endedAt);
  } else if (epoch.attempts > MAX_CURATION_ATTEMPTS) {
    deps.log(`[manager] ${user.userId}: curation kept failing; rotating with a code-only handoff`);
    handoff = codeOnlyHandoff(conv, endedAt);
  } else {
    const result = await curate(deps.runAgent, {
      cwd: userFolder(user),
      userName: user.name,
      kind: user.kind,
      memories: deps.memory.list(user.userId),
      conversation: fresh,
    });
    // Human-RSI is an evidence/proposal sink. It never mutates mastery silently,
    // and a missing/broken Python service must not block memory rotation.
    if (deps.humanRsi?.enabled ?? process.env.HRSI_ENABLED === '1') {
      try {
        const hrsi = await curateHumanRsi(user.userId, fresh, { dataDir: deps.dataDir, dbPath: deps.humanRsi?.dbPath });
        deps.log(`[manager] ${user.userId}: Human-RSI curated ${hrsi.proposals?.length ?? 0} pending proposal(s)`);
      } catch (err) {
        deps.log(`[manager] ${user.userId}: Human-RSI unavailable; continuing memory rotation (${err instanceof Error ? err.message : String(err)})`);
      }
    }
    const applied = deps.memory.apply(user.userId, toMemoryOps(result), `curator:${epoch.sessionId}`, deps.now());
    deps.log(`[manager] ${user.userId}: memory +${applied.added} ~${applied.updated} -${applied.deleted} (skipped ${applied.skipped})`);
    handoff = renderHandoff(result.handoff, conv, endedAt);
  }
  deps.epochs.setCurated(epoch.sessionId, endedAt, deps.now());

  if (closeAfter) {
    // Re-check right before closing: a message that arrived during curation
    // keeps the session alive (memory edits stay; the handoff is not used).
    const now = readConversation(deps.dataDir, epoch.anchor, epoch.sessionId, epoch.startedAt);
    const latest = turnStats(now);
    if ((latest.lastUserAt ?? 0) > epoch.lastUserAt || deps.isBusy(epoch.sessionId)) {
      deps.epochs.abort(epoch.sessionId, deps.now());
      deps.writeFolder(user);
      deps.log(`[manager] ${user.userId}: rotation cancelled, a new message arrived`);
      return;
    }
  }
  deps.epochs.saveHandoff(user.userId, epoch.sessionId, handoff, deps.now());
  deps.writeFolder(user);
  if (closeAfter) {
    const closed = await deps.closeSession(epoch.sessionId);
    if (!closed) throw new Error('botmux did not confirm the close');
  }
  deps.epochs.finish(epoch.sessionId, closeAfter ? 'rotated' : 'closed-elsewhere', deps.now());
  if (closeAfter && epoch.rotateRequested) await deps.notifyRotated?.(user, epoch).catch(err => deps.log(`[manager] ${user.userId}: /new notice failed: ${err instanceof Error ? err.message : String(err)}`));
  deps.log(`[manager] ${user.userId}: session ${epoch.sessionId.slice(0, 8)} ${closeAfter ? 'rotated' : 'curated after close'}`);
}

async function runExclusive(user: ManagerUser, epoch: Epoch, deps: RotationDeps, closeAfter: boolean): Promise<void> {
  if (busyUsers.has(user.userId) || runningJobs >= MAX_CONCURRENT_JOBS) return;
  if (!deps.epochs.beginRotation(epoch.sessionId, epoch.generation, deps.now())) return;
  busyUsers.add(user.userId);
  runningJobs++;
  try {
    await curateEpoch(deps.epochs.get(epoch.sessionId)!, user, deps, closeAfter);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    deps.epochs.fail(epoch.sessionId, message, deps.now());
    deps.log(`[manager] ${user.userId}: rotation failed (${message}); will retry`);
  } finally {
    busyUsers.delete(user.userId);
    runningJobs--;
  }
}

/**
 * One lifecycle pass. `live` are this bot's live p2p sessions. Epochs whose
 * session is no longer live are curated (closed elsewhere: /close, crash…).
 * Returns the jobs it started so callers/tests can await them.
 */
export function lifecycleTick(live: ObservedSession[], deps: RotationDeps): Array<Promise<void>> {
  const now = deps.now();
  const config = deps.config ?? DEFAULT_RETENTION;
  const jobs: Array<Promise<void>> = [];
  const liveIds = new Set(live.map(s => s.sessionId));

  for (const s of live) {
    const user = deps.users.byChat(s.chatId);
    if (!user) continue;
    let epoch = deps.epochs.ensure({ sessionId: s.sessionId, userId: user.userId, chatId: s.chatId, anchor: s.anchor, startedAt: s.createdAt, config, now });
    const stats = turnStats(readConversation(deps.dataDir, epoch.anchor, s.sessionId, epoch.startedAt));
    const action = decide(epoch, { alive: true, busy: s.busy, stats }, now);
    if (action.kind === 'bump') deps.epochs.bump(s.sessionId, action.lastUserAt, now);
    else if (action.kind === 'record') epoch = deps.epochs.recordCompletion(s.sessionId, {
      lastUserAt: action.stats.lastUserAt ?? 0, lastReplyAt: action.stats.lastReplyAt ?? 0,
      requestLength: action.stats.requestLength, executionSeconds: action.stats.executionSeconds,
    }, config, now);
    else if (action.kind === 'rotate') jobs.push(runExclusive(user, epoch, deps, true));
  }

  for (const epoch of deps.epochs.open()) {
    if (liveIds.has(epoch.sessionId)) continue;
    const user = deps.users.get(epoch.userId);
    if (!user) { deps.epochs.finish(epoch.sessionId, 'user-removed', now); continue; }
    const action = decide(epoch, { alive: false, busy: false, stats: { answered: true, requestLength: 0, executionSeconds: 0 } }, now);
    if (action.kind === 'curate_closed') jobs.push(runExclusive(user, epoch, deps, false));
  }
  return jobs;
}

/** Test hook. */
export function __resetRotationState(): void { busyUsers.clear(); runningJobs = 0; }
