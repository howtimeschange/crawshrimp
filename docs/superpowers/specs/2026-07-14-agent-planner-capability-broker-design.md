# 抓虾智能体 Planner + Capability Broker 方案

| 项 | 内容 |
|---|---|
| 文档 ID | `agent-planner-capability-broker` |
| 日期 | 2026-07-14 |
| 分支 | `codex/agent-browser-workspace` |
| 状态 | **实施对齐中**；Phase 0-3 的 L0/L1 回归已落地，L2 真实 Electron 验收仍 gated |
| 主方案 | [2026-07-12-crawshrimp-agent-runtime-design.md](./2026-07-12-crawshrimp-agent-runtime-design.md) |
| 关联路线图 | [2026-07-14-agent-script-first-roadmap.md](../plans/2026-07-14-agent-script-first-roadmap.md) |
| 读者 | 产品、工程、接手 Agent、代码审查者 |

---

## 1. 一句话

抓虾智能体从 **Search-first** 升级为 **Plan-first**：

> `pi-agent-core + pi-ai` 继续负责模型循环和 Provider 适配；抓虾 Gateway 继续拥有审批、凭证、浏览器绑定、任务执行和结果文件权威；中间新增 `Task Planner + Capability Broker`，先把用户目标拆成结构化意图，再用原子能力索引匹配脚本、SDK、Skill、数据分析或探查/编写能力。

这个方案不把完整 Pi agent/CLI monorepo 打包进抓虾，也不启用 Pi 内置文件、Shell、代码工具。Pi 是 loop 层，抓虾是能力和安全边界。

### 1.1 2026-07-14 实现复核结论

本轮对照当前代码后修正了以下偏差：

- `TaskIntent` 事件补齐 `intent_id`、`session_id`、`turn_id`、`source_message_ids`，让 `intent_plan` 不只是可读文本，也能被 UI 和审计回放。
- `CapabilityAtom` 补齐 `catalog_revision` 和 `examples`，保证能力索引可 diff、可校准、可解释。
- `CapabilityFit=partially_satisfies` 时不再自动进入 `scripts.inspect/run`，而是先询问用户是否执行可完成部分或进入探查/编写。
- `awaiting_approval` 状态下用户说“改成款号 ...”会走参数更新，不重新搜索、不直接审批。

仍未在本轮声明完成：

- Phase 4 Observe/Author Mode 只保留既有工具面和建议路径，尚未做端到端真实验收。
- L2 真实 Electron Browser Workspace 验收必须等待安全账号、allowlist、活跃 session、browser binding 和 Electron window identity 明确后运行。

---

## 2. 背景

当前 Agent Browser Workspace 已经具备以下基础能力：

- `pi-ai` Provider 接入和 Worker 循环。
- Gateway 工具面：`scripts.*`、`data.*`、`browser.*`、`author.*`。
- 脚本目录搜索、`search_token -> capability_ref -> prepared approval -> run` 的安全链路。
- Electron 内置 Browser Workspace、审批卡、结果文件附件。
- 全仓脚本矩阵和若干 fake runtime 自动化验证。

但真实用户体验仍会退化为：

1. 用户描述业务目标。
2. Worker 用关键词调用 `scripts.search`。
3. 搜索命中 top 5，模型或 fallback 选中一个脚本。
4. 缺参数时进入确认卡，但用户下一句自然语言没有回到 pending intent。
5. 会话重新搜索，用户看到重复的 `scripts.search` / `scripts.inspect`，没有进入执行。

这说明缺失的不是一个单独脚本，而是智能体编排层：

- 没有先拆解用户目标。
- 没有脚本能力原子化画像。
- 没有能力满足度解释。
- 没有 pending input / approval 的自然语言路由。
- 没有把“现有脚本够不够用”和“需要探查/编写”统一成一个决策过程。

---

## 3. 目标

### 3.1 产品目标

| 目标 | 说明 |
|---|---|
| 从关键词检索升级到目标理解 | 用户说自然语言后，先显示系统理解的任务、对象、动作、输出和缺失条件。 |
| 让已有脚本可被智能体自主调用 | Agent 能在全仓脚本中匹配能力、补参、申请审批、执行、监控、回传结果。 |
| 让缺能力时进入探查/编写模式 | 没有满足能力时，Agent 使用抓虾 Skill/SDK 做网页探查、自动化原型、脚本固化。 |
| 让上下文记忆可见 | 待补参、待确认、待执行状态优先接管下一句自然语言，不再重新搜索。 |
| 让 Browser Workspace 成为执行现场 | 执行脚本或探查网页时打开内置浏览器绑定，让用户实时看到进度。 |
| 让结果进入聊天上下文 | 结果文件作为聊天附件出现，并可继续被数据分析模块读取。 |

### 3.2 工程目标

| 目标 | 说明 |
|---|---|
| 保持 Gateway 权威 | 所有副作用、审批、凭证、浏览器绑定、文件读取都由 Gateway 控制。 |
| 保持 Pi 轻量集成 | 仅使用 Pi 的 loop/provider 能力，不嵌完整 CLI 壳。 |
| 能力索引可增量维护 | 从 manifest、参数 schema、脚本文档、Skill 说明、运行结果逐步补全。 |
| 回归可自动化 | 第一阶段用森马云盘、Temu、全仓 catalog 矩阵验证 Planner/Broker 行为。 |
| 可渐进上线 | 先以 shadow plan 和解释输出接入，再替换 fallback 关键词链路。 |

---

## 4. 非目标

- 不复制 Pi monorepo 源码进抓虾。
- 不启用 Pi 内置 read/write/edit/bash 工具。
- 不绕过 Gateway 直接操作 CDP、磁盘、Shell 或业务 API。
- 不把「我的脚本」和「任务中心」替换掉；它们仍是脚本与任务权威面。
- 不在第一阶段完成所有自动写脚本能力；第一阶段重点是现有脚本可懂、可选、可执行。
- 不让模型文本成为完成凭据；完成状态必须来自 Gateway 事件、任务引擎和结果文件。

---

## 5. 锁定决策

| ID | 决策 | 锁定值 |
|---|---|---|
| D1 | 编排策略 | 默认 `Plan-first`，不再默认 `Search-first`。 |
| D2 | Loop 层 | 使用 `pi-agent-core + pi-ai`，仅做模型循环、Provider、tool calling、stream、abort。 |
| D3 | 权威边界 | Gateway 是脚本、浏览器、审批、附件、分析、审计的唯一权威。 |
| D4 | 新增中间层 | 新增 `Task Planner`、`Capability Indexer`、`Capability Broker`、`Pending Intent Router`。 |
| D5 | 能力单位 | 脚本不只按名称/描述匹配，必须转成原子能力画像。 |
| D6 | 匹配结果 | Broker 必须输出 `fully_satisfies`、`partially_satisfies`、`no_match` 三类之一。 |
| D7 | 用户下一句路由 | 若会话有 `awaiting_input` 或 `awaiting_approval`，下一句自然语言先进入 pending router。 |
| D8 | 图形界面 | 默认展示任务推进状态和确认卡；候选脚本列表是可展开细节，不是主体验。 |
| D9 | 探查/编写 | 只有 `no_match` 或用户明确要求新自动化时，进入 observe -> draft -> verify -> install。 |
| D10 | 上线策略 | 第一阶段以脚本优先和 pending router 为主，不一次性重写全部 Worker。 |

---

## 6. 术语

| 术语 | 定义 |
|---|---|
| `TaskIntent` | Planner 产出的结构化任务理解，描述用户目标、实体、动作、输入、输出、风险和缺口。 |
| `CapabilityAtom` | 对一个脚本、SDK 方法、Skill 流程、数据工具或探查能力的原子化画像。 |
| `CapabilityFit` | Broker 对某个能力是否满足当前 `TaskIntent` 的判断。 |
| `PendingIntent` | 已经进入补参、审批或执行前暂停的意图，绑定 session、turn、approval、capability。 |
| `ExecutionPlan` | 可交给 Gateway 推进的执行计划，包含工具调用顺序、参数来源、审批策略和结果预期。 |
| `Observe/Author Mode` | 无可用脚本时，通过抓虾 Skill/SDK 观察网页、建模、执行一次性任务并可固化成脚本。 |

---

## 7. 总体架构

```text
┌──────────────────────────────────────────────────────────────┐
│ 用户自然语言                                                   │
└───────────────────────────────┬──────────────────────────────┘
                                ▼
┌──────────────────────────────────────────────────────────────┐
│ Agent Worker / Pi Loop                                        │
│ - Provider / model routing                                    │
│ - tool calling                                                │
│ - streaming text                                              │
│ - abort / budget hooks                                        │
└───────────────────────────────┬──────────────────────────────┘
                                ▼
┌──────────────────────────────────────────────────────────────┐
│ Pending Intent Router                                         │
│ - 当前 session 有 awaiting_input 时优先补参                   │
│ - 当前 session 有 awaiting_approval 时优先确认/拒绝/修改       │
│ - 明确换目标时才开启新 intent                                 │
└───────────────────────────────┬──────────────────────────────┘
                                ▼
┌──────────────────────────────────────────────────────────────┐
│ Task Planner                                                  │
│ - 拆 goal / actions / entities / constraints / outputs / risk │
│ - 生成 TaskIntent                                             │
└───────────────────────────────┬──────────────────────────────┘
                                ▼
┌──────────────────────────────────────────────────────────────┐
│ Capability Broker                                             │
│ - 读取 Capability Index                                       │
│ - 计算 fit                                                    │
│ - 选择脚本、数据分析、浏览器探查或编写路径                     │
└───────────────────────────────┬──────────────────────────────┘
                                ▼
┌──────────────────────────────────────────────────────────────┐
│ Crawshrimp Gateway                                            │
│ - scripts.search / inspect / run                              │
│ - updateApprovalParams / decideApproval                       │
│ - browser workspace binding                                   │
│ - data output / analysis                                      │
│ - author adapter install                                      │
└───────────────────────────────┬──────────────────────────────┘
                                ▼
┌──────────────────────────────────────────────────────────────┐
│ 现有脚本引擎 / Browser Workspace / data_sink / 任务中心        │
└──────────────────────────────────────────────────────────────┘
```

---

## 8. 组件职责

### 8.1 Agent Worker / Pi Loop

负责：

- 与模型供应商通信。
- 持有当前 turn 的工具定义。
- 调用 Gateway 暴露的受控工具。
- 将 Planner/Broker 结果以文本和步骤流呈现给用户。

不负责：

- 不直接读写文件。
- 不直接连接 CDP。
- 不保存凭证。
- 不绕过 Gateway 启动脚本。

### 8.2 Pending Intent Router

职责：

1. 在新用户消息进入 Planner 前，读取当前 session 是否存在 pending 状态。
2. 若 `awaiting_input`，尝试把用户文本解析为缺失参数或配置修改。
3. 若 `awaiting_approval`，尝试解析为 `allow_once`、`allow_session`、`reject` 或“修改参数”。
4. 若用户明确改变目标，例如“不是这个脚本，换森马云盘”，结束或取消旧 pending intent 后创建新 intent。

路由优先级：

| 当前状态 | 用户文本 | 行为 |
|---|---|---|
| `awaiting_input` | `208326102205`、`款号是 208326102205` | 调 `updateApprovalParams`。 |
| `awaiting_input` | `默认`、`就用当前登录账号` | 用默认参数补齐可默认项，仍缺必填则继续询问。 |
| `awaiting_approval` | `确认`、`继续`、`执行` | 调 `decideApproval(allow_once)`。 |
| `awaiting_approval` | `本会话都允许` | 若 policy 允许，调 `allow_session`。 |
| `awaiting_approval` | `拒绝`、`取消` | 调 `reject`。 |
| 任意 pending | `换成另一个款号` | 修改参数后重新 prepare。 |
| 任意 pending | `不要这个，重新找` | 取消当前 pending，进入新 Planner。 |

### 8.3 Task Planner

输入：

- 当前用户消息。
- 会话摘要。
- pending 状态。
- 已上传附件元数据。
- 当前 Browser Workspace URL/标题/绑定信息。
- 最近脚本结果和数据附件索引。

输出 `TaskIntent`：

```json
{
  "goal": "下载森马云盘中指定款号的模拍原图和平拍原图",
  "platforms": ["semir-cloud-drive"],
  "actions": ["search", "download"],
  "entities": [
    { "type": "item_code", "values": ["208326102205"] },
    { "type": "folder_name", "values": ["模拍原图", "平拍原图"] }
  ],
  "inputs": {
    "item_codes": ["208326102205"],
    "folder_targets": ["模拍原图", "平拍原图"]
  },
  "outputs": [
    { "type": "file_folder", "delivery": "chat_attachment" }
  ],
  "constraints": [
    "使用当前已登录的森马云盘会话",
    "执行过程在内置 Browser Workspace 可见"
  ],
  "risk": {
    "side_effect": "read_download",
    "egress": "local_file"
  },
  "missing_inputs": []
}
```

Planner 要求：

- 先抽象用户目标，不先选择脚本。
- 如果用户只给实体没有动作，要追问动作。
- 如果用户给了动作但缺执行关键参数，要只问缺失项。
- 若用户目标与当前 pending intent 高度一致，输出 `continuation=true`。
- 输出必须可被测试断言，不只是一段自然语言。

### 8.4 Capability Indexer

来源：

| 来源 | 可抽取信息 |
|---|---|
| `adapters/*/manifest.yaml` | adapter、task、name、description、entry_url、params、risk。 |
| 脚本参数 schema | required inputs、default、枚举、附件需求。 |
| 脚本文档和 notes | 业务别名、平台别名、输出含义、使用示例。 |
| 抓虾 Skill | observe、operate、distill、author 的通用能力。 |
| 运行历史 | 哪些意图成功匹配过哪个脚本，结果文件类型是什么。 |

输出 `CapabilityAtom`：

```json
{
  "capability_id": "script:semir-cloud-drive/batch_image_download",
  "source": "script",
  "adapter_id": "semir-cloud-drive",
  "task_id": "batch_image_download",
  "platform_atoms": ["semir-cloud-drive", "semir-cloud", "yunpan", "cloud-drive"],
  "action_atoms": ["search", "download", "collect_files"],
  "object_atoms": ["item_code", "image_folder", "folder_name"],
  "input_atoms": [
    { "id": "item_codes", "type": "item_code[]", "required": true },
    { "id": "folder_targets", "type": "folder_name[]", "required": false }
  ],
  "output_atoms": [
    { "type": "file_folder", "delivery": ["local_path", "chat_attachment"] }
  ],
  "preconditions": ["logged_in_browser_session"],
  "side_effects": ["read_remote", "download_local"],
  "risk": "L2",
  "examples": [
    "下载款号 208326102205 的模拍原图和平拍原图"
  ]
}
```

索引原则：

- manifest 是基础，但不是唯一来源。
- 原子能力可以人工补充，也可以由离线索引器生成候选后由测试校准。
- 能力索引不得包含凭证、Cookie、绝对敏感路径。
- 索引变更要可 diff，可回归。

### 8.5 Capability Broker

输入：

- `TaskIntent`
- `CapabilityIndex`
- 当前 policy
- 当前浏览器/附件/数据上下文

输出 `CapabilityFit`：

```json
{
  "fit": "fully_satisfies",
  "capability_id": "script:semir-cloud-drive/batch_image_download",
  "confidence": 0.86,
  "matched_atoms": {
    "platform": ["semir-cloud-drive"],
    "actions": ["search", "download"],
    "objects": ["item_code", "image_folder"]
  },
  "missing_inputs": [],
  "requires_approval": true,
  "reason": "该脚本支持按款号在森马云盘定位并下载图片文件夹，输出本地文件，可作为聊天附件回传。"
}
```

fit 语义：

| fit | 含义 | 下一步 |
|---|---|---|
| `fully_satisfies` | 现有能力可完成目标，缺参至多可向用户补齐。 | 进入 inspect / 补参 / approval / run。 |
| `partially_satisfies` | 能完成部分目标，剩余目标需要用户裁剪、额外参数或探查。 | 展示差距，询问是否执行可完成部分或进入探查。 |
| `no_match` | 现有脚本/数据工具不满足目标。 | 进入 observe/author mode。 |

Broker 必须解释：

- 为什么选这个能力。
- 为什么不是 top 关键词命中的其他脚本。
- 缺什么输入。
- 会产生什么输出。
- 是否会触发浏览器、下载、远端读取或写操作。

### 8.6 Execution Orchestrator

负责把 `CapabilityFit` 转成 Gateway 调用：

| 阶段 | Gateway 调用 |
|---|---|
| 能力绑定 | `scripts.search` 或未来的 `capabilities.resolve`。 |
| 参数检查 | `scripts.inspect`。 |
| 补参暂停 | `scripts.run` 返回 `awaiting_input` 或直接由 Gateway 创建 input approval。 |
| 更新参数 | `updateApprovalParams(approval_id, params)`。 |
| 审批 | `decideApproval(approval_id, allow_once/allow_session/reject)`。 |
| 执行监控 | `scripts.get_run`、turn events、Browser Workspace events。 |
| 结果发布 | `result_files`、`data_list_outputs`、`data_preview_table`、`data_summarize_output`。 |

要求：

- Worker 不保存可执行 capability secret。
- capability token 和 approval ID 仍由 Gateway 生成、校验和过期。
- 模型不能凭 `adapter_id/task_id` 直接启动任务。
- 每个执行计划要有可审计事件。

### 8.7 Result Analyst

职责：

- 将脚本产出的文件索引为 session 可见附件。
- 根据用户请求读取结果文件摘要、表格 preview 或结构化数据。
- 输出聊天文案、分析摘要或报告。

第一阶段只要求：

- 对下载类任务展示结果文件列表。
- 对表格类任务能用已有 data tools 预览和总结。
- 不把本地任意路径暴露给模型。

---

## 9. 关键流程

### 9.1 现有脚本完全满足

用户：

> 帮我在森马云盘找款号 208326102205，下载这个款的模拍原图和平拍原图两个文件夹。

流程：

1. Pending Router 确认当前无待处理 input/approval。
2. Planner 输出 `TaskIntent`。
3. Broker 匹配 `semir-cloud-drive` 下载能力，fit 为 `fully_satisfies`。
4. UI 展示“我理解你要下载指定款号的两个图片文件夹，已找到森马云盘下载能力”。
5. Orchestrator 调 `scripts.inspect` 获取 schema。
6. 如果参数足够，Gateway prepare 浏览器执行预览并发 `approval_required`。
7. 用户点确认或说“继续”。
8. Pending Router 调 `decideApproval`。
9. Gateway 在内置 Browser Workspace 绑定下执行。
10. 结果文件作为聊天附件出现。

成功标准：

- 不展示无关 top 5 作为主体验。
- 不选深绘、天猫、Shein 脚本。
- 用户说“继续”不会重新搜索。
- 执行现场使用内置 Browser Workspace。

### 9.2 缺必填参数

用户：

> 帮我下载森马云盘这个款的模拍原图。

Planner：

- 识别平台、动作、目标文件夹。
- 发现缺 `item_codes`。

UI：

> 需要补充款号。

用户：

> 208326102205。

Pending Router：

- 将文本解析为 `item_codes=["208326102205"]`。
- 调 `updateApprovalParams`。
- 不开启新搜索。

### 9.3 部分满足

用户：

> 下载森马云盘款号 208326102205 的模拍原图、平拍原图，并自动生成主图评分报告。

Broker：

- 下载能力 fully satisfies 下载部分。
- 评分报告能力未知或只支持另一个流程。
- 输出 `partially_satisfies`。

UI：

- 告诉用户可先下载两个文件夹。
- 说明评分报告需要进入分析/探查，或让用户确认是否先执行下载。

### 9.4 无匹配进入探查/编写

用户：

> 这个新后台帮我导出近 7 天异常商品，并以后固化成脚本。

Broker：

- no_match。

流程：

1. 打开 Browser Workspace。
2. 调抓虾 Skill/SDK 的 observe。
3. 建页面模型和安全计划。
4. 执行只读导出或请求用户批准副作用。
5. 生成 workflow journal。
6. 用户选择“一次性结束”或“固化成脚本”。
7. 固化时进入 `author.*`，走安装审批。

---

## 10. UI/UX 行为

### 10.1 默认消息形态

Agent 不应首先输出脚本命中列表，而应输出任务推进：

```text
我理解你要做：
下载森马云盘中款号 208326102205 的「模拍原图」和「平拍原图」文件夹。

可用能力：
已匹配「森马云盘图片文件夹下载」，能按款号定位并下载文件夹。

执行前确认：
将使用当前已登录的森马云盘浏览器会话，下载文件到本地并作为聊天附件回传。
```

脚本候选列表放到“为什么选它 / 查看候选”折叠区。

### 10.2 步骤列表

推荐步骤：

1. 理解任务：`intent.plan`
2. 匹配能力：`capability.match`
3. 检查参数：`scripts.inspect`
4. 等待补参：`approval awaiting_input`
5. 等待确认：`approval awaiting_approval`
6. 执行任务：`scripts.run`
7. 回传结果：`result_files`
8. 分析结果：`data.*`

### 10.3 确认卡

确认卡必须来自真实 `approval_required`，有真实 `approval_id`。fixture 只能作为视觉 demo，不能被当作运行证明。

确认卡应显示：

- 任务标题。
- 用户目标摘要。
- 使用的能力。
- 参数与可编辑字段。
- 浏览器执行现场状态。
- 输出预期。
- 风险和审批动作。

### 10.4 自然语言继续

Composer 在 pending 状态下可以继续输入自然语言，但提交后优先走 Pending Router：

- “继续” -> approve。
- “就用默认” -> update params 或 approve。
- “款号是 208326102205” -> update params。
- “改成 208326102206” -> update params and reprepare。
- “取消” -> reject。

---

## 11. 数据结构

### 11.1 TaskIntent

```ts
type TaskIntent = {
  intent_id: string
  session_id: string
  turn_id: string
  goal: string
  continuation: boolean
  platforms: string[]
  actions: string[]
  entities: Array<{
    type: string
    values: string[]
    confidence: number
  }>
  inputs: Record<string, unknown>
  outputs: Array<{
    type: string
    delivery: 'chat_attachment' | 'message' | 'report' | 'task_center'
  }>
  constraints: string[]
  missing_inputs: string[]
  risk: {
    side_effect: 'read_only' | 'read_download' | 'local_write' | 'remote_mutate' | 'irreversible'
    egress: 'none' | 'local_file' | 'remote_service'
  }
  source_message_ids: string[]
}
```

### 11.2 CapabilityAtom

```ts
type CapabilityAtom = {
  capability_id: string
  source: 'script' | 'data_tool' | 'browser_skill' | 'author_skill' | 'sdk'
  adapter_id?: string
  task_id?: string
  label: string
  platform_atoms: string[]
  action_atoms: string[]
  object_atoms: string[]
  input_atoms: Array<{
    id: string
    type: string
    required: boolean
    default?: unknown
  }>
  output_atoms: Array<{
    type: string
    delivery: string[]
  }>
  preconditions: string[]
  side_effects: string[]
  risk: 'L0' | 'L1' | 'L2' | 'L3'
  examples: string[]
  catalog_revision: string
}
```

### 11.3 CapabilityFit

```ts
type CapabilityFit = {
  fit: 'fully_satisfies' | 'partially_satisfies' | 'no_match'
  capability_id?: string
  confidence: number
  matched_atoms: Record<string, string[]>
  missing_inputs: string[]
  missing_capabilities: string[]
  requires_approval: boolean
  reason: string
  next_action:
    | 'inspect_script'
    | 'ask_user'
    | 'prepare_approval'
    | 'run_data_analysis'
    | 'enter_observe_author_mode'
}
```

### 11.4 PendingIntent

```ts
type PendingIntent = {
  pending_intent_id: string
  session_id: string
  turn_id: string
  task_intent_id: string
  capability_id: string
  approval_id?: string
  state: 'awaiting_input' | 'awaiting_approval' | 'dispatching' | 'running'
  params: Record<string, unknown>
  missing_inputs: string[]
  browser_binding_id?: string
  expires_at: string
}
```

---

## 12. Gateway API 增补

第一阶段可以不一次性新增公开 API，而是在现有 Worker 内部组合已有工具。长期建议 Gateway 增补两个受控接口：

### 12.1 `intent.plan`

用途：

- 记录 Planner 输出。
- 给 UI 和审计提供可回放的结构化理解。

输入：

```json
{
  "session_id": "session-1",
  "turn_id": "turn-1",
  "user_text": "帮我在森马云盘找款号 208326102205...",
  "context_refs": []
}
```

输出：

```json
{
  "task_intent": { "goal": "...", "actions": ["search", "download"] }
}
```

### 12.2 `capabilities.resolve`

用途：

- 用 `TaskIntent` 解析出最佳能力。
- 返回 fit 和解释。

输出：

```json
{
  "fit": "fully_satisfies",
  "capability_id": "script:semir-cloud-drive/batch_image_download",
  "reason": "..."
}
```

第一阶段若不加新 API，也必须在 Worker 中保留同等结构化对象并写入 turn events，避免只靠 assistant 文本。

---

## 13. 安全与权限

### 13.1 边界

- Pi/Worker 不拥有真实副作用能力。
- Gateway 校验所有工具参数和 capability token。
- 浏览器绑定由 Gateway/Main 管理。
- 结果文件通过附件/数据工具读，不暴露任意本地路径。
- 探查/编写模式只在允许范围内运行，安装 adapter 必须审批。

### 13.2 风险分级

| 风险 | 示例 | 行为 |
|---|---|---|
| L0 | 列脚本、解释能力 | 可自动。 |
| L1 | 只读页面观察、结果预览 | 可按 policy 自动或轻提示。 |
| L2 | 下载文件、本地写入、读取业务数据 | 需要确认卡或 session grant。 |
| L3 | 上传、发布、删除、批量修改、外发数据 | 强审批，不允许静默执行。 |

### 13.3 防错要求

- Broker 低置信度不得直接执行。
- `partially_satisfies` 不得伪装成完成。
- `awaiting_input` 状态下禁止 allow 直接执行。
- 用户文字确认必须绑定当前 approval_id。
- 模型不能把 fixture approval 当作真实 approval。

---

## 14. 实施阶段

### Phase 0: Shadow Planner

目的：不改变现有执行，只记录 Planner 输出和 Broker 解释。

验收：

- 森马云盘用例能生成正确 `TaskIntent`。
- Temu 用例能生成正确 `TaskIntent`。
- 普通“列出脚本”不会被误判为执行。

### Phase 1: Pending Intent Router

目的：修复“用户补参/确认后重新搜索”。

验收：

- `awaiting_input` 后输入款号会调用 `updateApprovalParams`。
- `awaiting_approval` 后输入“继续”会调用 `decideApproval`。
- 修改参数会 reprepare。
- 取消会 reject。

### Phase 2: Capability Indexer + Broker

目的：替代 top-hit 关键词选择。

验收：

- 森马云盘下载目标不会选中深绘、天猫、Shein。
- Temu 商品数据目标仍能选中 Temu 能力。
- 全仓每个 catalog task 至少有基础 atom。
- Broker 解释可读且可测试。

### Phase 3: UI Task Progress

目的：把图 4 从 fixture 变成真实状态。

验收：

- 真实 `approval_required` 才显示确认卡。
- 步骤列表显示 `intent.plan`、`capability.match`。
- 脚本候选列表折叠展示。
- Browser Workspace 在 prepare/run 时展开并绑定当前任务。

### Phase 4: Observe/Author Mode

目的：无现成能力时进入抓虾 Skill/SDK 探查和固化。

验收：

- `no_match` 能生成观察计划。
- 探查过程有 journal。
- 用户可选择一次性结束或安装为脚本。
- 安装走 `author.*` 审批。

---

## 15. 验收用例

### 15.1 森马云盘金路径

输入：

> 帮我在森马云盘找款号 208326102205，下载这个款的模拍原图和平拍原图两个文件夹。

断言：

- `TaskIntent.platforms=["semir-cloud-drive"]`。
- `TaskIntent.actions` 包含 `search` 和 `download`。
- `TaskIntent.entities` 包含 `item_code=208326102205`。
- `CapabilityFit.fit="fully_satisfies"`。
- 选中 capability 属于 `semir-cloud-drive`。
- 若进入 pending，用户“继续”不触发新 `scripts.search`。
- 结果文件进入聊天附件。

### 15.2 缺动作追问

输入：

> 208326102205 这个款号。

断言：

- 若无 pending intent，Planner 追问“要查询、下载、导出还是分析”。
- 不直接搜索脚本。

### 15.3 pending 补参

前置：

- 当前 session 有 `awaiting_input`，缺 `item_codes`。

输入：

> 208326102205。

断言：

- 调 `updateApprovalParams`。
- 不调 `scripts.search`。

### 15.4 pending 确认

前置：

- 当前 session 有 `awaiting_approval`。

输入：

> 继续执行。

断言：

- 调 `decideApproval(allow_once)`。
- 不调 `scripts.search`。

### 15.5 无匹配

输入：

> 这个新后台帮我导出近 7 天异常商品，以后固化成脚本。

断言：

- Broker 输出 `no_match` 或 `partially_satisfies`。
- UI 进入探查/编写建议。
- 不伪称已有脚本可以完成。

---

## 16. 测试策略

| 层级 | 测试 |
|---|---|
| Unit | Planner schema、atom extraction、fit scoring、pending text routing。 |
| Contract | `TaskIntent -> CapabilityFit -> Gateway call` 序列快照。 |
| Catalog Matrix | 全仓 task 生成基础 `CapabilityAtom`，inspect 不破坏 capability_ref。 |
| UI Reducer | `intent_plan`、`capability_match`、`approval_required` 事件合并。 |
| Worker | pending 状态下自然语言不触发新 search。 |
| L2 Smoke | Electron 内置 Browser Workspace 展开、真实 approval、真实结果附件。 |

第一批必跑：

- `app/agent-worker/src/runtimeAdapter.test.mjs`
- `app/src/renderer/utils/agentWorkbenchState.test.js`
- `tests/test_agent_full_catalog_matrix.py`
- `tests/test_semir_cloud_drive_manifest.py`
- `scripts/agent-l2-experience-smoke.py` 在安全账号和 allowlist 明确后运行。

---

## 17. 迁移策略

1. 保留现有 `scripts.search -> inspect -> run` 作为 Gateway 底层能力。
2. 在 Worker 里先加入 shadow Planner，不改变执行。
3. 对 pending input/approval 先接管下一句自然语言。
4. 引入 Capability Indexer 生成基础 atoms。
5. Broker 只在高置信度时替代旧 top-hit 选择。
6. 旧关键词搜索退为 fallback，并在 UI 上弱化为“查看候选”。
7. `no_match` 再进入 observe/author mode。

---

## 18. 与现有主方案的关系

本 spec 是 `2026-07-12-crawshrimp-agent-runtime-design.md` 的增补，不推翻主方案：

- 继续坚持 Pi core 做 loop，Gateway 做权威。
- 继续使用 opaque `search_token`、`capability_ref` 和 prepared approval。
- 继续禁止 Pi 内置 Shell/File tools。
- 继续让 Browser Workspace 服务执行可见性。

本 spec 修正的是实际体验层：

- 从直接关键词找脚本，改为先任务理解。
- 从 top-hit 选择，改为能力满足度判断。
- 从每句新开搜索，改为 pending intent 优先。
- 从 fixture 确认卡，改为真实 approval 驱动的执行界面。

---

## 19. 审查清单

代码审查时重点看：

- Planner 输出是否结构化、可测试、可审计。
- Broker 是否会错误高置信度选择脚本。
- pending router 是否会误把新任务当作确认。
- `awaiting_input` 是否仍禁止直接 approval。
- `approval_id` 是否始终来自真实 Gateway。
- Browser Workspace 是否绑定当前任务，不回退到独立 9222 体验。
- 结果附件是否通过 Gateway/data tools 暴露，不泄漏任意路径。
- 探查/编写模式是否有明确审批边界。

---

## 20. 第一轮实施建议

推荐最小落地顺序：

1. 新增 `TaskIntent` 和 `CapabilityFit` 类型及事件，不改变 UI。
2. 在 Worker 中实现 pending intent router，先修复“继续/款号后重新搜索”。
3. 为 `semir-cloud-drive` 和 `temu` 生成基础 atoms。
4. 用 Broker 替换 `pickPreferredSearchHit` 的高风险路径。
5. UI 增加 `intent.plan` 和 `capability.match` 步骤。
6. 森马云盘金路径做 L1 fake runtime 和 L2 真实 Electron 验收。

完成这 6 步后，用户体验应从“永远在找脚本”变成“理解目标、说明能力、补参确认、打开内置浏览器执行、回传结果”。
