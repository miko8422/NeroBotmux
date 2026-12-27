# MikuBot Manager 框架需求

## 1. 文档目的

本文定义 MikuBot Manager 的基础框架需求。它描述 Manager 如何作为一个长期运行的智能会话主机，接收外部输入，调度执行会话，观察执行进展，注入控制消息，汇总结果并恢复自身状态。

本文不定义具体业务领域、用户产品流程、角色人设或内容插件。任何具体平台、模型供应商、终端实现和外部调度器都必须通过适配器接入。

## 2. 核心目标

MikuBot Manager 应满足以下目标。

1. Manager 是一个长期存在的逻辑会话。模型进程重启、模型切换、上下文轮换和宿主恢复都不能改变 Manager 的逻辑身份。
2. Manager 可以创建和管理多个执行会话。执行会话拥有独立任务、状态、上下文、权限和工作目录。
3. Manager 可以实时观察执行会话，而不暂停、不接管、不改变执行会话当前回合。
4. Manager 可以把控制消息排队注入执行会话，也可以在明确允许时进行 steer、interrupt 或 close。
5. Manager 可以根据事件、时间点和恢复检查主动 wake，避免持续轮询模型，降低 token 和进程开销。
6. Manager 可以在多个并发任务之间保持进度、依赖、阻塞原因和结果证据。
7. Manager 的 harness、工具、MCP、技能、工作目录和记忆空间必须与执行会话隔离。
8. 所有状态变化、控制动作、唤醒、结果和归档都必须可追踪、可恢复、可审计。

## 3. 角色定义

### 3.1 Manager

Manager 是系统唯一的统一智能接口。它承担以下职责。

- 理解外部输入并维护当前目标
- 判断任务是否需要执行会话
- 拆分任务并建立执行计划
- 创建、观察、控制和关闭执行会话
- 评估执行会话的进度、风险、阻塞和完成证据
- 选择下一次 wake 的原因和时间
- 维护跨上下文窗口的 handoff
- 向外部接口汇报状态、结果和需要用户决策的事项

Manager 不直接承担大型执行任务。需要修改代码、运行长任务或执行独立计划时，Manager 应创建执行会话并继续保持对话能力。

### 3.2 执行会话

执行会话是任务级运行单元。它可以承载编码、命令、分析或其他被授权的工作。

执行会话必须具备独立的以下资源。

- 会话标识和任务标识
- 工作目录
- 模型和 provider 配置
- 工具、MCP 和技能配置
- 权限与 capability 集合
- 输出事件和控制队列
- 生命周期和归档记录

### 3.3 外部接入端

外部接入端负责把消息、结构化意图、附件和回复目标转换为统一输入或输出。它可以来自聊天平台、语音整理器、CLI、HTTP、定时器或其他系统。

外部接入端不应直接读写会话数据库，也不应直接控制执行进程。

## 4. 设计边界

### 4.1 基础框架负责的内容

- 逻辑会话和执行会话管理
- 事件存储和事件游标
- 控制消息队列
- 非阻塞观察
- wake 调度
- 上下文窗口和 epoch handoff
- provider、执行后端和接入端适配器
- capability 隔离
- 终端或控制台访问授权
- 结果归档和恢复
- Manager 的 Runtime API

### 4.2 基础框架不包含的内容

- 某个具体行业或项目的业务规则
- 固定的用户 onboarding 流程
- 固定的人设、语气和角色卡
- 固定的聊天平台协议
- 固定的弱模型实现
- 固定的新闻、订阅、日报、知识库或内容源
- 把某一个模型或执行后端写死为唯一实现
- 把平台事件直接映射为业务动作

弱模型或外部整理器可以通过 `InputAdapter` 提交结构化输入，也可以通过 `OutputAdapter` 接收 Manager 的简短确认和状态。它们不属于 Manager 基础框架本身。

## 5. 总体架构

```text
外部输入与输出适配器
        │
        ▼
   Manager API
        │
        ▼
   Manager Host
  ├─ 输入协调器
  ├─ 计划与分发器
  ├─ 观察与评估器
  ├─ Wake 调度器
  ├─ Context / Epoch 管理器
  ├─ 记忆连接器
  └─ 汇报与归档协调器
        │
        ▼
   Runtime Kernel
  ├─ Session Supervisor
  ├─ Event Store
  ├─ Control Queue
  ├─ Wake Store
  ├─ Provider Adapter
  ├─ Execution Backend
  ├─ Isolation Manager
  └─ Terminal / Control Gateway
        │
        ▼
   本地执行进程和会话后端
```

Manager Host 只依赖 Runtime Kernel 的稳定契约。具体执行后端、模型、终端和聊天平台都通过 adapter 接入。

## 6. Manager 长期会话

### 6.1 逻辑身份

Manager 必须有稳定的 `managerSessionId`。以下事件发生时，逻辑身份保持不变。

- 模型进程退出或重启
- provider 或模型切换
- 上下文窗口达到预算
- 显式开始新 epoch
- Runtime 进程恢复
- 记忆或上下文重新加载

### 6.2 Manager harness 隔离

Manager 使用独立的 harness 配置。

- Manager 专属工作目录
- Manager 专属工具清单
- Manager 专属 MCP 清单
- Manager 专属技能清单
- Manager 专属环境变量
- Manager 专属 memory namespace
- Manager 专属 capability

执行会话不能自动继承 Manager 的内部工具、MCP、技能、环境变量或控制权限。每项能力必须显式授予。

### 6.3 Manager 生命周期

```text
created → starting → idle ⇄ working ⇄ sleeping
                         │       │
                         │       └─ waiting_input
                         └───────── blocked

working / sleeping / waiting_input / blocked
              │
              ▼
     completed / failed / closed
              │
              ▼
           archived
```

Manager 逻辑会话可以长期存在。模型进程可以按 epoch 轮换，底层进程的生命周期不等于逻辑会话的生命周期。

## 7. 输入与输出模型

### 7.1 统一输入

所有输入都先转换为 `InputEnvelope`。

```ts
interface InputEnvelope {
  source: string
  conversationId: string
  actorId: string
  text?: string
  structuredIntent?: unknown
  attachments?: Attachment[]
  replyTarget?: Record<string, unknown>
  capabilities?: string[]
}
```

基础框架只负责保存和路由这些字段。字段的业务解释由 Manager policy 或插件完成。

### 7.2 统一输出

Manager 输出应包含以下信息。

- 面向用户的文本
- 结构化状态
- 目标会话标识
- 需要用户操作的事项
- 证据引用
- 目标接入端的 reply target

输出适配器负责将统一输出转换为具体平台的消息、卡片、通知或终端内容。

## 8. 执行会话调度

### 8.1 创建会话

Manager 创建执行会话时必须提供以下内容。

- 任务标识
- 父 Manager 会话标识
- 工作目录
- 执行 provider
- 模型配置
- capability 集合
- 上下文预算
- 任务目标和完成条件

创建成功后，Manager 立即获得一个可观察的执行会话记录。创建动作必须产生事件。

### 8.2 多会话并发

Manager 可以同时管理多个执行会话。每个会话必须有独立的观察游标、控制队列、状态、错误和归档。

Manager 不得用单一全局状态覆盖多个执行会话。所有动作都必须带有明确的 `sessionId`。

### 8.3 观察而不暂停

观察接口必须满足以下约束。

- 只读当前输出、事件或状态
- 不发送输入
- 不打断当前执行回合
- 不改变执行会话的 provider 状态
- 支持基于事件序号或 cursor 的增量读取
- 支持 Manager 和用户分别读取

Manager 应优先读取增量事件和状态摘要。只有在需要证据时才读取完整输出。

### 8.4 控制注入

控制动作分为四类。

| 模式 | 语义 |
| --- | --- |
| `queue` | 在安全边界等待后注入，不打断当前回合 |
| `steer` | 请求执行会话改变当前方向，要求后端支持 |
| `interrupt` | 明确打断当前执行，必须记录操作者和原因 |
| `close` | 关闭执行会话并开始归档流程 |

默认模式必须是 `queue`。控制消息必须具有幂等键，重复请求不能造成重复注入。

## 9. Manager 观察与评估

Manager 的观察机制分为三个层次。

### 9.1 事件观察

Runtime 产生事件时，Manager 可以被标记为需要 wake。事件包括状态变化、输出增量、控制结果、错误、完成和关闭。

### 9.2 时间步 wake

Manager 不应持续让模型运行或持续向模型发送完整状态。它应在以下时机 wake。

- 新用户输入
- 执行会话进入关键状态
- 控制消息需要重试或确认
- 任务达到 deadline
- 计划任务到期
- 一段时间没有收到预期进展
- Runtime 恢复后进行 recovery scan
- 用户显式请求观察

多个 wake 请求必须支持合并。相同会话、相同原因和相近时间的请求应通过幂等键去重。

### 9.3 评估动作

每次 Manager wake 时只加载必要的信息。

1. 读取上次处理位置之后的事件增量
2. 读取执行会话的当前状态
3. 读取待处理控制消息和失败重试信息
4. 读取任务目标、完成条件和依赖状态
5. 判断是否需要继续观察、注入、重新调度、关闭、归档或向用户汇报

Manager 的评估结果必须写入事件或决策记录，不能只存在模型输出中。

## 10. 失败不漏报机制

系统必须把“执行完成”和“用户收到汇报”区分开。

### 10.1 执行事实

执行会话必须产生以下事实记录。

- started
- progress
- waiting_input
- blocked
- completed
- failed
- closed
- archived

### 10.2 汇报事实

每条需要外部发送的汇报必须有 delivery 状态。

- prepared
- queued
- sent
- acknowledged
- failed
- retrying

只有执行事实和汇报事实都能被检索时，Manager 才能判断一次任务是否完整结束。

### 10.3 恢复策略

- Runtime 启动时扫描未确认的 wake
- 扫描处于 working 但长时间无事件的执行会话
- 扫描已完成但未归档的执行会话
- 扫描已生成但未发送的汇报
- 对可重试动作使用幂等键
- 对不可自动重试的动作生成明确的 blocked 状态
- 恢复过程本身产生事件

## 11. Context 与 Epoch

### 11.1 固定上下文窗口

Manager 和执行会话都必须声明 context budget。构建上下文时不能无限追加完整历史。

优先级建议如下。

1. 当前目标和硬约束
2. 当前 epoch handoff
3. 活跃执行会话及其阻塞状态
4. 未处理控制和待发送汇报
5. 最近输入和最近决策
6. 事件增量
7. 相关记忆
8. 更早的历史摘要

低优先级内容达到预算时可以被压缩或省略，但必须记录省略范围。

### 11.2 Epoch 触发条件

以下情况应创建新的 epoch。

- context budget 达到阈值
- Manager 进程重启
- provider 或模型切换
- 显式开始新会话
- 恢复时无法验证当前上下文
- 旧 epoch 已不再适合继续工作

### 11.3 Handoff 内容

每次 epoch 轮换必须写入 handoff packet。

- 逻辑会话标识
- 当前目标
- 已确认的决策
- 未完成承诺
- 硬约束
- 未解决问题
- 活跃执行会话摘要
- 每个执行会话的当前状态和任务
- 待处理控制
- 待发送汇报
- 最近事件序号
- 证据引用

新 epoch 只加载 handoff、必要事件增量和有限滑动窗口。epoch 之间通过 handoff 和事件存储传递信息，不依赖模型上下文永久保留全部历史。

## 12. 记忆要求

记忆必须是可替换的连接器，而不是 Manager 核心依赖。

- Manager 记忆使用独立 namespace
- 执行会话不能默认读取 Manager 记忆
- 记忆读取必须受 context budget 限制
- 记忆写入必须带来源和证据引用
- 记忆系统不可替代事件存储
- 没有记忆后端时，Manager 仍必须可以运行

长期事实、任务状态、事件和归档必须分开存储。

## 13. 定时任务边界

定时任务只能 wake Manager。

定时任务默认不得直接创建执行会话。Manager 被唤醒后可以读取任务定义、评估当前状态并继续轻量工作。只有来自用户请求或明确 Manager 计划的重任务，才允许创建执行会话。

该边界用于避免后台定时任务无限创建工作进程，也保证 Manager 始终是统一调度者。

## 14. API 要求

基础 Runtime API 至少应提供以下能力。

### Manager 入口

- 提交文本或结构化输入
- 创建或恢复 Manager 会话
- 查询 Manager 状态
- 切换 Manager provider 或模型
- 请求 Manager wake

### Session 管理

- 列出会话
- 查询单个会话
- 读取事件增量
- 读取当前观察结果
- 创建执行会话
- 提交控制消息
- 关闭会话
- 归档会话

### 用户访问

- 为用户创建只读或读写 grant
- 撤销 grant
- 获取终端或控制台入口
- 查询会话状态和最近事件

### 归档检索

- 按会话检索
- 按任务检索
- 按时间范围检索
- 按 provider、状态和结果检索
- 返回摘要、证据和产物引用

所有写操作必须支持认证、授权、幂等键和审计记录。

## 15. 安全与隔离

- Manager 只能控制被授权的执行会话
- 用户 grant 必须绑定主体、会话、权限和过期时间
- 执行会话不能通过普通工具调用绕过 Manager 的控制边界
- 观察权限和控制权限分离
- `interrupt`、`close`、provider 切换等高影响动作必须记录操作者和原因
- 外部输入不能直接变成 shell 命令或控制消息
- 工作目录必须经过允许范围校验
- Manager 的凭据、工具和 MCP 配置不能自动泄漏给执行会话

## 16. 成本与效率要求

系统必须以事件增量和时间步 wake 为默认方式。

- 不持续向 Manager 发送完整会话屏幕
- 不在每个时间片唤醒模型
- 合并相同 wake
- 每个执行会话保存观察 cursor
- 只在状态变化、异常、deadline 或用户请求时提升观察频率
- 上下文使用固定预算和优先级裁剪
- 大型输出只保存引用或摘要，按需读取原文
- Manager 睡眠时 Runtime 仍继续保存事件和控制队列
- 进程恢复后从事件序号继续，而不是重新读取全部历史

验收时应记录每个用户输入、每次 wake、每次模型调用和每次上下文构建的 token 与延迟统计。

## 17. 分阶段交付

### Stage 0：契约和边界

- 定义 Session、Event、Control、Wake、Epoch、Archive、Input、Output 和 Grant 契约
- 明确 Manager 与执行会话隔离规则
- 移除基础框架中的业务语义

### Stage 1：Runtime Kernel

- 事件存储
- 会话监督器
- 控制队列
- wake 存储和调度器
- 归档存储
- capability 管理

### Stage 2：Manager Host

- 长期 Manager 逻辑会话
- 输入协调器
- 执行会话分发器
- 非阻塞观察器
- 评估和决策记录
- 汇报状态机

### Stage 3：Context 和 Recovery

- 固定 context budget
- epoch handoff
- 增量事件读取
- Runtime 重启恢复
- 未确认 wake 和汇报恢复

### Stage 4：接入端和用户访问

- 通用输入适配器
- 通用输出适配器
- Dashboard 查询接口
- 用户终端 grant
- 只读观察和读写控制

### Stage 5：成本和可靠性验收

- wake 合并
- token 与延迟统计
- 并发执行会话测试
- 进程崩溃恢复测试
- 控制幂等测试
- 失败汇报和重试测试
- 安全边界测试

## 18. 完成标准

只有满足以下条件，Manager 基础框架才算完成。

1. Manager 可以长期保持一个稳定逻辑会话。
2. Manager 可以并发创建和管理多个执行会话。
3. Manager 可以观察执行会话且观察不会打断执行。
4. Manager 可以队列注入、steer、interrupt 和 close，并且动作可审计。
5. Manager 可以通过事件和时间步 wake 工作，不需要持续轮询模型。
6. Manager 可以在固定 context window 下跨 epoch 继续同一需求。
7. Manager 可以在 Runtime 重启后恢复未完成工作和未发送汇报。
8. 执行完成、归档完成和用户收到汇报是三个可区分的事实。
9. Manager 与执行会话的 harness、工具、MCP、技能、工作目录和记忆空间彼此隔离。
10. 基础框架不包含业务语义、固定用户流程或具体平台实现。
11. 所有外部接入端和执行后端都通过稳定 adapter 接入。
12. 关键动作具备认证、授权、幂等和审计能力。
