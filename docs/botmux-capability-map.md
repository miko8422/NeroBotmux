# botmux 能力取舍

NeroBotmux 只抽取 botmux 的通用运行时能力，新的基础层位于 `src/foundation`。旧的 `src/manager`、`src/im/lark`、daemon 和 dashboard 代码继续作为兼容层与迁移参考，不能被当作新基础层的依赖。

## 进入基础层的能力

| 能力 | 新基础层位置 | 取舍 |
| --- | --- | --- |
| 长期 Manager session | `manager-host.ts` | 只有一个逻辑 Manager host，使用 durable session/event 记录 |
| execution session 生命周期 | `supervisor.ts` | create、observe、control、close、archive |
| 无中断观察 | `supervisor.observe()` | 只调用 adapter 的只读 observe，不注入、不 interrupt、不 resume |
| 排队注入与中断 | `contracts.ts`、`store.ts` | control message 持久化，支持幂等键和顺序 drain |
| time-step wake | `wake-scheduler.ts`、`manager-host.ts` | Manager 由事件和到期 wake 唤醒，空闲时不轮询模型 |
| 固定 context window 与 epoch | `context.ts` | 超过 entry 或字符上限时生成 handoff 并创建新 epoch |
| session 归档 | `manager-host.ts`、`store.ts` | 关闭后保存摘要、状态、事件数量 |
| Lark 接入 | `lark-adapter.ts` | 将 Lark event 归一化为通用 InputEnvelope，发送走 transport |
| botmux kernel 接入 | `kernel-adapter.ts` | 仅依赖 launch/observe/inject/interrupt/close 五项能力 |

## 保留在兼容层，后续按需迁移

这些模块有运行价值，但不应该污染基础层的通用语义。

- botmux daemon、worker pool、session store 的具体进程管理
- 原有 dashboard、terminal、CLI 命令和认证
- Lark WebSocket 连接、卡片渲染、reaction 和历史 API 的具体实现
- 用户、群组、bot registry 和权限实现
- provider/runtime 发现和模型切换实现

## 明确排除

以下内容不属于基础层，当前不会迁移。

- persona、role cards、AGENTS.md 产品提示词
- news、feeds、daily digest
- project aliases、workspace 约定和具体项目工作流
- Manager 产品命令的业务分支
- 特定团队的群组、用户、on-call、meeting 规则

## 迁移规则

旧模块只能通过 `BotmuxKernel`、`LarkTransport`、`ExecutionAdapter` 或未来的 provider adapter 接入。新功能先落在 `src/foundation`，再由产品层选择性调用。这样可以继续使用 botmux 已经验证的 session kernel，同时让 Manager 语义、Lark 平台和未来其他输入来源保持可替换。

