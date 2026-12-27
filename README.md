# NeroBotmux

NeroBotmux is the foundation repository for the next MikuBot Manager system.
It starts from the native botmux session runtime so existing session lifecycle,
non-destructive observation, control and Lark transport behavior remain
available while the Manager framework is rebuilt above them.

The executable remains `botmux` during this foundation stage. Renaming the
binary is deferred until the new Manager contracts and migration boundary are
stable.

The framework requirements are in
[`docs/mikubot-manager-framework-requirements.md`](docs/mikubot-manager-framework-requirements.md).

The new foundation is documented in
[`docs/foundation-architecture.md`](docs/foundation-architecture.md), with the
botmux capability selection recorded in
[`docs/botmux-capability-map.md`](docs/botmux-capability-map.md). The foundation
uses the native botmux kernel through a narrow adapter and deliberately leaves
product workflows outside that layer.

For a clean machine without Bun, `node_modules` or registry access, the
foundation smoke test runs with Node 22+ alone:

```bash
npm run foundation:smoke
```

The full legacy botmux build and Vitest suite still require the dependencies
listed in `package.json`.

---

# Legacy botmux baseline

The section below is retained as a compatibility reference for the original
botmux product. Its Manager and Lark behavior is being migrated selectively
through the foundation contracts and is not the definition of the new base.

A personal Feishu (Lark) assistant that manages all your AI coding sessions and keeps you up to date on AI news. It is built on [botmux](https://github.com/deepcoldy/botmux), which runs Codex / Claude Code sessions behind Feishu bots.

You talk to one bot, **ManagerBot**. Its personality comes from a role card. ManagerBot:

- **launches Codex sessions** in any project folder and gives you a writable web-terminal link to work in;
- **knows every session**: which project and folder it belongs to, whether it's alive or closed, what it was started for and what it's doing now;
- **watches sessions** and sends you an urgent in-app alert with a short brief when one finishes, closes or needs you;
- **sends a morning brief at 09:00**: X (Twitter), AINews, Hacker News, trending papers and GitHub Trending, with each source as its own message;
- **searches on demand**: X (archived or live) and arXiv;
- **reacts to its own replies** with a mood emoji.

Small questions are answered directly and leave nothing behind. Only real engineering sessions are recorded.

---

## How it works

```mermaid
flowchart LR
    U["You (Feishu DM)"] <--> MB["ManagerBot<br/>Codex session · role card"]
    MB -->|botmux manager …| CLI["manager CLI"]
    CLI <-->|signed loopback IPC| EX["Executor bot daemon<br/>(apiOnly, no Feishu)"]
    EX --> S1["Codex session A"]
    EX --> S2["Codex session B"]
    U -. web terminal .-> S1
    CLI --> REG[("registry.sqlite<br/>sessions · projects · watches")]
    CLI --> NEWS[("news.sqlite<br/>tweets · feeds · delivered")]
    CLI --> X["twitter-daily-digest<br/>(twscrape)"]
    CLI --> F["AINews · HN · HF Papers<br/>GitHub Trending · arXiv"]
    MD["ManagerBot daemon<br/>30 s tick"] --> REG
    MD -->|watch fired: wake + urgent buzz| U
```

There are two Feishu bots:

| Bot | Role |
|---|---|
| **ManagerBot** (`MANAGER_APP_ID`) | The only bot that talks to you. It runs Codex in its private folder `~/.botmux/manager/workspace`, whose `AGENTS.md` holds its rules. |
| **Executor** (`APP_ID`) | Runs the sessions ManagerBot launches. It's set to `apiOnly`, so it never connects to Feishu and never messages you. |

---

## Requirements

- macOS or Linux, with `tmux`.
- [Bun](https://bun.sh) 1.4.2. botmux keeps a pinned copy at `~/.botmux/tools/bun-1.4.2/bun`.
- [Codex CLI](https://github.com/openai/codex), installed and logged in.
- Two Feishu custom apps with bot capability, event subscription over a long connection, and messaging permissions.
- Optional, for the X brief: the `twitter-daily-digest` project at `~/.botmux/chat-workspace/twitter-daily-digest`, with its `.venv` set up and an imported X session (see that project's README).

---

## Setup (first time)

```bash
bun install --frozen-lockfile
bun run build

# 1. Credentials. .env is git-ignored; never commit it.
cat > .env <<'EOF'
APP_ID="cli_xxx"              # executor bot
APP_SECRET="..."
MANAGER_APP_ID="cli_yyy"      # ManagerBot
MANAGER_APP_SECRET="..."
EOF

# 2. Register the executor bot with botmux (interactive wizard; creates ~/.botmux/bots.json)
bun dist/cli.js setup

# 3. Add ManagerBot, make the executor apiOnly, write ManagerBot's AGENTS.md,
#    install the role cards and pick a persona (backs up bots.json first)
bun dist/cli.js manager setup --env-file .env --role natsume

# 4. Point the global `botmux` command at this checkout
bun run use:here
export PATH="$HOME/.botmux/bin:$PATH"   # add to ~/.zshrc
```

Start the services (next section), send ManagerBot a first message in Feishu, then create the 09:00 routine in that chat. The chat ID (`oc_…`) is in ManagerBot's session store:

```bash
sqlite3 ~/.botmux/data/session-stores/$MANAGER_APP_ID/sessions.db \
  "select distinct json_extract(row,'$.chatId') from sessions"

cd ~/.botmux/manager/workspace
botmux schedule add "0 9 * * *" "每日信息简报（按你的新闻规则执行）：
1) 运行 botmux manager news collect，整理成一条 X 简报发给我，发送成功后运行 news posted <run-id>。
2) 运行 botmux manager feeds collect，每个来源单独发一条消息，全部发送后运行 feeds posted <run-id>。" \
  --name "X 每日简报" --chat-id oc_xxx --lark-app-id "$MANAGER_APP_ID" \
  --workdir ~/.botmux/manager/workspace --top-level
```

---

## Start / stop

```bash
bun run start      # build, then start the supervisor, both bot daemons and the dashboard
bun run stop
bun run restart    # build, then restart (live sessions are restored)
bun run status
bun run logs
```

Always check `bun run status` after starting: every row should show `online`. The start command prints "started" even if a bot daemon crashed during startup.

**Dashboard:** run `botmux dashboard` and open the printed `?t=…` link once per browser to log in. After that, clicking a live session's terminal opens it with write access. The link is an admin credential, so don't share it.

---

## Using ManagerBot

Talk to it in your own words, in a Feishu DM. For example:

| You say | It does |
|---|---|
| "Start a session in ~/code/shop-api to fix the login timeout" | Launches Codex there, replies with the web-terminal link, and mentions other live sessions in that folder |
| "What's running in shop-api?" / "What is the login-fix session doing?" | Answers from the registry: original task, latest request, to-dos |
| "Tell me when it's done" | Watches it; you get an urgent alert with a brief when it finishes |
| "Give me the link for that session again" / "Close it" | Sends the link / closes it |
| "What's on Twitter about GRPO this week?" | Searches the archive, or X live |
| "Find recent papers on agentic RL" | arXiv search |
| "Run today's digest" | Runs the morning routine now |

### Team members, memory and lifetime

ManagerBot serves registered team members only; each gets their own DM session, folder, memory and daily brief (see `docs/mikudance/plan-v2-multiuser.md`).

```bash
botmux manager users add alice --contact alice@corp.com --name Alice --roots ~/work/alice   # admin, from a host terminal
botmux manager users list | show alice | suspend alice | roots alice --add ~/work/shared | persona alice natsume
botmux manager memory list --as alice          # what ManagerBot remembers about Alice
botmux manager digest set --as alice --on --time 09:00 --blocks x,hn,papers
```

- A ManagerBot conversation lives 2 h after the last answered message plus a short log-decay; then important things are saved to that user's memory, a handoff is written, and the next message starts a fresh session that already knows both.
- The daily brief and watch alerts are delivered outside the conversation (one message per source).
- `botmux manager` scopes everything to the calling user; from a host terminal you act as admin (`--as <user>` to act for someone).
- Each profile's coding sessions run on its own executor (`local_<id>_<cli>`, apiOnly, sandboxed to its workspace folders, own Codex history), created on first launch; `launch --cli claude-code` picks another CLI. `users sandbox <id> off` makes a profile use the shared executor instead (needed for folders inside `~/.botmux`).
- **Group chats** can be one shared profile: `botmux manager groups add infra --chat oc_… --name "Infra" --roots ~/work/infra --notify alice,bob`. Everyone in the group can then use ManagerBot there; unregistered groups get a reply with their chat id (`groups pending` lists them).
- `botmux manager audit` shows who launched, closed, linked or changed what.

### Chat commands

MikuDance answers these itself in a ManagerBot chat (`src/manager/commands.ts`); settings are stored on the chat's profile, so they survive conversation rotations. `/help` lists only what the sender may use.

| Command | Who |
|---|---|
| `/help`, `/status`, `/model` (show), `/models`, `/memory` | anyone in the chat |
| `/model <model> [effort]`, `/effort <level>`, `/model code [codex\|claude-code] <model> [effort]`, `/model reset`, `/new` (= `/clear`), `/forget <id>`, `/digest on\|off\|HH:MM` | the profile: the member in their DM; in a group only its `--notify` members; admins anywhere |
| `/users`, `/groups`, `/audit [n]`, `/model for <id> …`, `/models allow a,b \| any` | admins (role `admin` or the bot owner) |
| `/mcp`, `/plugin`, `/cd`, `/repo` | admins only in ManagerBot chats; other botmux commands keep botmux's owner-only rule |

- `/model` switches the live conversation right away (its CLI restarts with the context kept) when it isn't mid-answer; effort applies from the next conversation.
- `/model code …` is the default for coding sessions this profile launches; `launch --model` still wins.
- `/new` saves memory and a handoff first, then starts a fresh conversation and says so.

### `botmux manager` reference

ManagerBot runs these itself; you can also use them from a terminal.

| Command | Purpose |
|---|---|
| `list [--project P] [--cwd DIR] [--alive]` | Sessions grouped by project, then folder |
| `show <ref>` | One session: task, latest request and reply, to-dos |
| `launch --cwd DIR --task "…" [--title T]` | Start a Codex session and print its terminal link |
| `link <ref>` / `close <ref>` | Terminal link / close |
| `watch <ref> [--note …]` / `unwatch <ref>` / `watches` | Completion alerts |
| `project list` / `project set DIR NAME` / `project alias NAME NICK` | Project names |
| `news collect` / `news posted <run>` | X digest, and marking it delivered |
| `news search "<q>" [--live]` / `news recent` / `news status` | X archive and live search |
| `feeds collect` / `feeds posted <run>` | AINews · Hacker News · Papers · GitHub Trending |
| `arxiv search "<words>" [--recent] [--category cs.CL]` | Paper search |
| `sync` / `setup` | Refresh the registry / install or update the configuration |

`<ref>` can be a session-ID prefix or words from the session's title or task.

---

## Where things live

| Path | Contents |
|---|---|
| `~/.botmux/bots.json` | Bot configuration: ManagerBot has `manager: true` and `managerExecutor`; the executor has `apiOnly: true` |
| `~/.botmux/manager/workspace/AGENTS.md` | ManagerBot's rules, generated by `manager setup` |
| `~/.botmux/data/team-roles/<appId>.md` | Active persona; profiles are in `~/.botmux/data/role-profiles/` |
| `~/.botmux/data/manager/registry.sqlite` | Sessions, projects, watches |
| `~/.botmux/data/manager/news.sqlite` | Tweets, feed items, digest runs, what was delivered |
| `~/.botmux/chat-workspace/twitter-daily-digest/` | X collector (separate project) |
| `~/.botmux/logs/` | Daemon logs (`daemon-1` = ManagerBot) |

## Repository layout

Everything outside the paths below is botmux, kept as is.

| Path | What |
|---|---|
| `src/manager/` | MikuDance: manager CLI, registry, watchers, news and feeds, `AGENTS.md` template |
| `src/im/lark/reaction-emoji.ts` | Feishu reaction emoji list (for `botmux send --react`) |
| `role_cards/` | Persona cards (`default`, `god`, `natsume` = `夏目.txt`, `soul_1`) |
| `test/manager-*.test.ts` | MikuDance tests |
| `docs/mikudance/` | Plans: `plan-v1.md` (current), `plan-v0.md` (superseded) |
| `docs/botmux/` | Upstream botmux README and docs |

Small hooks into botmux:
- `src/core/dashboard-ipc-server.ts`: `GET /api/manager/digest`;
- `src/daemon.ts`: the manager tick (registry sync and watchers);
- `src/bot-registry.ts`: the `manager` and `managerExecutor` fields;
- `src/cli.ts`: the `manager` command and `send --react`;
- `src/dashboard/web/sessions-page.tsx`: the owner gets a writable terminal on click.

## Development

```bash
bun run build
npx vitest run test/manager-*.test.ts   # MikuDance tests
bun run test                            # full suite
bun dist/cli.js manager setup --env-file .env   # after changing the AGENTS.md template
bun run restart
```

ManagerBot reads `AGENTS.md` only when a conversation starts. After changing its rules, close its current session, for example with `/close` in the DM, so your next message starts fresh.

## Troubleshooting

- **The 09:00 brief didn't arrive.** The Mac was probably asleep. The scheduler only catches up a missed daily run within 2 hours. Keep the Mac plugged in, or set a daily wake with `sudo pmset repeat wakeorpoweron MTWRFSU 08:55:00`.
- **The X brief says the quota is used up.** X rate-limits timelines for about 15 minutes. The collector waits and retries up to twice. Avoid running `news collect` several times in a row.
- **The dashboard terminal shows "link expired".** The browser isn't logged in. Run `botmux dashboard` and open its link.
- **A terminal link won't open on your phone.** Links use the host's detected address (a VPN interface, for example). Make sure the device can reach that address.

## License

MIT. MikuDance is a derivative of botmux (© botmux contributors, MIT); see `LICENSE` and `NOTICE`.
