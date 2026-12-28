# Human-RSI Knowledge Bank 集成

Human-RSI 已放在 `services/human-rsi-bank/`，它保留自己的 SQLite schema、ontology、curator 和 FastAPI/CLI。NeroBotmux 通过 `src/manager/human-rsi.ts` 调用 Python CLI，不把 Python 数据库逻辑复制进 TypeScript。

**本地环境**

```bash
cd services/human-rsi-bank
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

默认数据库在 `${SESSION_DATA_DIR}/human-rsi/bank.sqlite3`，没有 `SESSION_DATA_DIR` 时使用 `~/.botmux/human-rsi/bank.sqlite3`。可用 `HRSI_DB_PATH` 指定独立测试库，`HRSI_PYTHON` 指定 Python，`HRSI_SERVICE_ROOT` 指定服务目录。

**ManagerBot 命令**

```bash
botmux manager hrsi search "KV cache"
botmux manager hrsi context "KV cache"
botmux manager hrsi mastery llm.attention.kv_cache
botmux manager hrsi plan "attention"
botmux manager hrsi probe local.concept
botmux manager hrsi proposals
botmux manager hrsi approve prop_xxx
botmux manager hrsi reject prop_xxx --note "需要更多证据"
```

首次调用会自动创建用户和 seed ontology。`curate` 只写 evidence 与待审批 proposal，批准前不会改变 mastery。轮转接入是容错的，设置 `HRSI_ENABLED=1` 后才会将新增 transcript 送入 curator。Python 服务故障只记录日志，原有 memory rotation 继续完成。

**验证**

```bash
cd services/human-rsi-bank && .venv/bin/python -m pytest -q
bun test test/human-rsi.test.ts
```

`HRSI_DB_PATH=/tmp/hrsi-test.sqlite3` 可用于模拟 transcript → proposal → approve/reject → context 的独立端到端流程。
