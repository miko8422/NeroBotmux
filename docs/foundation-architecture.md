# NeroBotmux 基础层

这份架构用于承载后续 MikuBot Manager 需求。Manager 是一个长期逻辑 session，重型工作由 execution session 承担。Manager 可以继续处理输入，也可以在后台观察和调度 execution session。

## 数据流

```text
Lark / Telegram / API / future source
              │ InputEnvelope
              ▼
       ManagerHost + ContextLedger
        │ event wake       │ execution request
        ▼                  ▼
    WakeScheduler     SessionSupervisor
                              │ ExecutionAdapter
                              ▼
                     native botmux kernel
```

`ManagerHost` 不持续轮询模型。输入、定时任务或显式外部信号写入 wake，只有到期时才唤醒 Manager。`SessionSupervisor.observe()` 是非破坏性读取，适合展示进度和评估调度。注入、中断、关闭都先进入持久化 control queue，再由执行器按顺序消费。

## 长期会话和上下文

`ContextLedger` 采用固定的 entry 数和字符上限。窗口达到上限后关闭当前 epoch，保存最近内容形成 handoff，再创建新 epoch。epoch 之间通过 handoff 传递当前需求、最近决策和未完成线索，避免把全部历史重复塞进每次请求。

## 定时任务边界

定时任务只能唤醒 Manager。`scheduleJob(..., { startsExecution: true })` 会被拒绝。Manager 在被唤醒后可以根据任务内容显式创建 execution session，这个边界保证调度逻辑和重型执行逻辑分离。

## 接入 botmux 内核

`BotmuxKernelAdapter` 只需要一个小接口。它不依赖 botmux 的 Manager、Lark 或产品命令模块。现有 daemon 或 worker pool 可以在兼容层提供这个接口，未来替换内核时无需修改 ManagerHost、context、wake 和 archive 逻辑。

