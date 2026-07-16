# 抓虾通用智能体平台方案

| 项 | 内容 |
|---|---|
| 文档 ID | `crawshrimp-general-agent-platform` |
| 日期 | 2026-07-16 |
| 分支 | `codex/agent-browser-workspace` |
| 状态 | 定稿；进入实施计划前需用户复核 |
| 首个标杆场景 | 新后台接入：把未知页面沉淀为可复用抓虾导出能力 |
| 核心体验要求 | 有记忆、有人格、有灵魂、会使用和沉淀 skills、可自主使用 shell/文件系统、支持定时任务和心跳 |

## 1. 结论

抓虾智能体应定位为产品内的通用智能体平台：以网页自动化 harness 工程化为第一重点，并深度适配抓虾现有 adapter/task/data/browser 生态。它不是脚本搜索器、脚本菜单增强，也不只是运营低代码助手。

用户输入的是运营目标，例如“这个页面以后要能自动导出”，系统负责观察页面、搜索历史知识、判断现有能力是否可复用、形成探查 review、让用户选择单次处理或固化，最后在审批后把可靠流程沉淀成抓虾 adapter/task。

现有 adapter/task 仍是核心资产，但它们在新平台中是 `Capability`，不是产品心智。平台心智从“我知道要跑哪个脚本”升级为“我知道要完成哪个目标，并能自主使用合适工具把能力沉淀下来”。

方向上应尽量贴近 Grok Build 这类通用 coding agent 的强内核：agent loop、tool schema、shell、文件读写、patch/edit、长任务、hook、sandbox、workspace、permission、memory、skills 都是一等能力。抓虾的差异在于：把网页自动化、浏览器绑定、抓取数据、adapter/task 固化、任务中心和定时运行做成工程化 harness，而不是把智能体限制在几个业务按钮里。

智能体必须具备以下六个产品特征：

- **记忆**：能记住运营上下文、历史任务、用户偏好、页面经验和已沉淀流程，并在后续任务中主动复用。
- **人格**：有稳定、可感知的交互风格，像一个可靠运营同事，而不是每次随机口吻的工具调用器。
- **灵魂**：有一组不可随意漂移的工作原则，例如证据优先、不伪装成功、尊重审批、帮助用户沉淀能力。
- **Skills**：能按任务选择合适技能包，遵守技能步骤完成网页观察、脚本固化、数据分析，并把成功流程反向沉淀成新 skill 或 adapter 经验。
- **自主权**：在受信工作区内能读取文件、写文件、打 patch、执行 shell、安装依赖、运行测试、分析失败并继续迭代；权限由 trust profile、sandbox、approval、审计和回滚点管理，而不是一刀切禁用。
- **持续性**：能把稳定任务配置成定时数据抓取，用心跳判断长跑任务是否健康，并在卡住、跳过、失败时给出可复盘证据。

## 2. 背景

当前分支已具备智能体底座：

- `scripts.search -> scripts.inspect -> scripts.run` 可调用现有任务引擎。
- `browser.observe`、Browser Workspace、CDP binding 可观察网页并展示执行过程。
- `author.draft_adapter -> author.validate_adapter -> author.install_adapter` 可在受控开发区写入、校验、审批安装 adapter。
- `data.list_outputs`、`data.preview_table`、`data.summarize_output` 可基于 `output_ref` 分析导出结果。
- Gateway/SQLite 是会话、turn、事件、审批、附件、worker token、prepared intent 的唯一事务权威。
- `core/scheduler.py` 已基于 APScheduler 支持 persisted task schedule；`task_schedules`、Task Center、`run-now`、daily/weekly、UTC+8 时间和启停归档已经存在。
- `task_runs.last_seen_at`、`phase`、`current_row`、`records_count` 与 `data_sink.heartbeat_run` 已提供基础心跳；云任务侧也已有 lease renew/heartbeat 语义。

当前脚本资产约为 20 个 adapter、65 个任务，覆盖 Temu、天猫、Shopee、TikTok、Shein、Lazada、速卖通、京东、唯品会、森马云盘、MOP、PLM、Amazon、跨境调研、微盟等场景。继续把这些能力堆成菜单会增加使用负担；需要上移到运营目标层。

## 3. 产品目标

### 3.1 一句话目标

在抓虾桌面产品内构建“目标驱动”的通用智能体平台：智能体理解用户目标，自动规划、匹配能力、读写工作区、执行 shell/浏览器/脚本、观察、分析、复盘，并把成功探索沉淀为可复用能力。

### 3.2 成功标准

| 标准 | 说明 |
|---|---|
| 目标输入 | 用户可以用业务话术发起任务，不需要知道 adapter/task 名称 |
| 能力匹配 | 系统能解释为什么选择某些现有脚本、数据工具、浏览器工具或 author 工具 |
| 可控执行 | 所有副作用继续走 Gateway、审批、Browser Binding、任务中心 |
| 证据闭环 | 结论必须引用 event、review、output_ref、截图、页面观察或运行结果 |
| 可复盘 | 任务结束后自动生成 review，说明达成情况、阻塞点、产物和下一步 |
| 可沉淀 | 一次性网页探索可被用户选择固化为 adapter，但不能绕过校验和审批 |
| 可自主构建 | 智能体可在授权工作区读写文件、执行 shell、编辑脚本、跑测试，并把 diff、命令、产物和风险解释清楚 |
| 可持续运行 | 可把已验证的数据抓取任务设为定时任务，并用心跳/看门狗发现卡住、跳过、失败和需要登录 |

### 3.3 非目标

- 不把 Grok Build、Pi、Codex、Hermes 等外部 CLI/TUI 壳嵌为抓虾主界面。
- 不整体重写 Python/FastAPI 后端。
- 不为了“纯自研”重复实现 Grok Build、Pi 中已经成熟的 agent loop、provider、tool schema、memory、hook、sandbox、skill/agent definition 等基础能力。
- 不无审查地整仓复制 Grok Build 或 Pi 源码；允许在 license、NOTICE、体积、平台和安全边界通过后，依赖、适配或小范围移植其中稳定模块。
- 不替代“我的脚本 / 任务中心”的权威运行面。
- 不把 shell、文件写入、编辑、依赖安装、测试运行永久排除在智能体能力之外；这些是通用智能体必备能力，但必须通过工作区、权限、沙箱、审计、diff 和回滚边界开放。
- 不允许无边界的系统级越权：任意 JS eval、任意 CDP 命令、敏感路径读写、凭证读取、生产发布/删除/上传等高风险副作用仍必须按风险等级审批或禁止。
- 不允许模型仅凭文本声称任务完成；必须有 Gateway 持久事件和证据。
- 不允许 `author.validate_adapter` 动态执行生成脚本；动态试跑必须是单独能力并按真实风险审批。

## 4. 首个标杆场景：新后台接入

### 4.1 用户故事

用户打开一个新后台页面，对智能体说：

> 这个页面以后要能自动导出。

智能体应完成：

1. 观察当前页面结构、URL、标题、可见文本、表格、按钮、筛选器和下载入口。
2. 搜索现有 adapter、probe bundle、knowledge card，判断是否已有能力可复用。
3. 如果已有能力满足，建议直接使用现有能力并说明依据。
4. 如果没有匹配，形成持久化探查 review。
5. 在 review 中说明：页面目标、可用 API/DOM 线索、建议参数、风险、预期产物、固化可行性。
6. 用户选择 `one_off` 时，只完成本次探索或结束，不写入 adapter。
7. 用户选择 `solidify` 时，进入 `author.draft_adapter -> author.validate_adapter -> author.install_adapter`。
8. 安装必须由服务端计算 descriptor/hash，用户批准后 copy 安装；禁止 link、覆盖和静默安装。

### 4.2 标杆场景验收

| 验收项 | 要求 |
|---|---|
| Observe | 产生 `explore_started`、`explore_findings`、`explore_choice_required` 事件 |
| Knowledge | 至少执行一次现有能力/知识搜索，证明不是直接写新脚本 |
| Review | review payload 只包含公开字段，不泄露本地路径、WebSocket、CDP target、凭证 |
| Choice | `one_off` 不产生 adapter artifact；`solidify` 仅在 development zone 开启 |
| Draft | draft 产物只能写入受控 artifact 目录，路径和后缀受 allowlist 限制 |
| Validate | validate 只做静态检查，不执行生成脚本 |
| Install | install 等待人工 approval，批准后复验 hash，copy/no-overwrite |
| Recovery | cancel、interrupt、backend restart 后没有 dangling approval、token、artifact、prepared intent |

## 5. 平台分层

```text
User Goal
  -> Goal Layer
  -> Personality / Soul Policy
  -> Planner Layer
  -> Skill Layer
  -> Capability Graph
  -> Workspace / Shell Layer
  -> Schedule / Heartbeat Layer
  -> Gateway Tool Execution
  -> Evidence / Output / Review
  -> Memory / Knowledge
```

### 5.1 Goal Layer

负责把自然语言转为业务目标，而不是直接转为工具调用。

```text
OpsGoal {
  goal_id
  session_id
  turn_id
  user_text
  domain             // onboarding | export | diagnosis | content | monitor | research | approval
  target_platforms
  target_objects     // page | table | sku | material | review | price | order | product
  desired_outcome
  success_criteria
  created_at
}
```

首个 P0 只要求可靠识别 `onboarding`：未知页面自动导出接入。

### 5.2 Personality / Soul Policy

人格和灵魂不是 prompt 装饰，而是可配置、可审计的行为策略。

```text
AgentPersona {
  persona_id
  display_name
  tone                 // pragmatic | patient | concise | coaching
  domain_focus         // ecommerce_ops | data_ops | content_ops
  interaction_rules[]
  default_questions[]
  user_preferences[]
}

AgentSoulPolicy {
  policy_id
  principles[]         // evidence_first, no_fake_success, approval_respect, teach_and_distill
  refusal_rules[]
  escalation_rules[]
  review_rules[]
}
```

P0 默认人格：

- 直接、务实、面向运营结果。
- 先确认目标和约束，再执行。
- 遇到风险先解释原因，不用技术细节压用户。
- 能主动说“这一步可以沉淀成能力”。

P0 默认灵魂原则：

- **证据优先**：没有页面观察、run 结果、output_ref 或 review 证据时，不宣称完成。
- **副作用诚实**：远端商家后台、审批、上传、发布、删除等动作不能用本地 rewind 伪装撤销。
- **审批尊重**：用户授权必须绑定具体工具、参数、hash、页面 binding 和风险。
- **能力沉淀**：重复任务要推动从临时操作变成 skill、adapter 或 knowledge card。
- **运营可读**：结论面向运营动作，不把内部 CDP、路径、token、堆栈暴露给用户。

### 5.3 Planner Layer

负责把 `OpsGoal` 变成可解释计划。计划是用户可见对象，不是隐藏 prompt。

```text
OpsPlan {
  plan_id
  goal_id
  status             // draft | awaiting_input | awaiting_approval | running | completed | blocked | failed
  steps[]
  required_inputs[]
  approval_points[]
  expected_outputs[]
  fallback_paths[]
}
```

新后台接入的默认计划：

1. `browser.observe` 观察页面。
2. `knowledge.search` 搜索相似页面、历史 probe、已有 adapter。
3. `scripts.search` 搜索是否已有导出任务。
4. 生成 explore review。
5. 等待用户选择 `one_off` 或 `solidify`。
6. 若固化，调用 author tools。

### 5.4 Skill Layer

Skills 是智能体的方法库，负责告诉智能体“遇到某类任务应该怎么做”，不同于 Capability Graph 中的可调用工具。

```text
AgentSkill {
  skill_id
  name
  domain               // web_onboarding | data_analysis | adapter_authoring | browser_operation
  trigger_patterns[]
  required_capabilities[]
  safety_boundaries[]
  procedure_steps[]
  evidence_requirements[]
  distillation_rules[]
  version
}
```

平台首批定义的 skills。P0 必须启用前四个；数据分析和定时抓取按后续分期开启，但 schema 和 trace 边界从一开始保留：

| Skill | 用途 | 关系 |
|---|---|---|
| `general-agent-skill` | 任务分解、文件搜索、shell 执行、patch/edit、测试、复盘 | 通用智能体底座；P0 即引入权限模型 |
| `web-onboarding-skill` | 新后台页面观察、判断导出路径、形成 explore review | 驱动首个标杆场景 |
| `crawshrimp-adapter-skill` | 生成 manifest/task/script 草稿并解释校验要求 | 约束 `author.*` 与 workspace 写入路径 |
| `web-automation-skill` | 选择 API-first、DOM、下载、分页、表格读取等网页操作策略 | 约束观察和一次性操作 |
| `data-analysis-skill` | 基于 output_ref 做表格预览、摘要、诊断和报告 | 服务后续数据分析与组合任务 |
| `scheduled-data-crawl-skill` | 把稳定导出任务配置为定时抓取，定义心跳、跳过策略、失败复盘 | 服务 P3 定时数据抓取 |

Skill 使用规则：

- Planner 先选择 skill，再选择 capability/tool。
- Skill 只能约束方法和证据，不直接获得副作用权限。
- Skill 触发必须写入 plan/review，便于用户知道智能体按什么方法工作。
- 成功的新后台接入流程可以沉淀为 knowledge card；稳定重复后再沉淀为 adapter 或 skill 更新。
- Skill 版本必须记录，避免后续行为变化无法解释。

### 5.5 Capability Graph

能力图谱把现有脚本和工具变成可组合节点。

```text
CapabilityNode {
  capability_id
  source             // adapter_task | data_tool | browser_tool | author_tool | workspace_tool | ai_tool | knowledge
  adapter_id
  task_id
  title
  platform
  domains[]
  object_types[]
  actions[]
  input_schema
  output_schema
  browser_required
  risk_profile
  prerequisites[]
  evidence_examples[]
  reliability_score
  updated_at
}
```

P0 图谱来源：

- `adapters/*/manifest.yaml`
- `core/agent/capabilities/script_profiles.py` 生成的 capability profile
- `knowledge_service` 的历史 probe/notes/card
- `AgentStore` 中成功的 explore review 与 install 记录

图谱不替代 Gateway policy。它用于规划和解释，真实调用仍按 tool、参数、风险和审批实时计算。

### 5.6 Execution Layer

真实执行仍通过现有 Gateway tool surface：

| 域 | P0 工具 |
|---|---|
| 脚本 | `scripts.search`、`scripts.inspect`、`scripts.run` |
| 数据 | `data.list_outputs`、`data.preview_table`、`data.summarize_output` |
| 浏览器观察 | `browser.observe`、`knowledge.search` |
| 编写固化 | `author.draft_adapter`、`author.validate_adapter`、`author.install_adapter` |
| 工作区 | `workspace.read_file`、`workspace.list_dir`、`workspace.grep`、`workspace.apply_patch`、`workspace.write_file`、`workspace.diff` |
| Shell | `shell.exec`、`shell.kill`、`shell.task_output` |
| 状态 | turn/session/event/approval/attachment/prepared intent |

Renderer 和 Worker 不得保存或回写私有运行时对象。公开事件必须经过 DTO allowlist。

工作区和 shell 工具不是普通运营按钮，而是通用智能体内核能力。默认可见，但按 `TrustProfile` 决定是否需要逐次确认、会话确认、项目确认或禁止：

```text
TrustProfile {
  mode                  // operator_safe | developer_workspace | trusted_project | restricted_prod
  workspace_root
  writable_roots[]
  denied_paths[]
  shell_policy          // deny | read_only_commands | allow_once | allow_session | allow_project
  network_policy        // deny | allowlist | inherited
  destructive_policy    // deny | approval_required | allow_with_rollback
  max_runtime_seconds
  max_output_bytes
  secrets_redaction
  checkpoint_policy     // before_write | before_shell_write | before_install | manual
}
```

推荐默认：

| 模式 | 适用场景 | shell / 写文件策略 |
|---|---|---|
| `operator_safe` | 普通运营用户跑现有能力、看数据、定时导出 | shell 默认不可用；文件写入仅限导出/报告/approval artifact |
| `developer_workspace` | 新后台接入、adapter 草稿、自动化脚本固化 | 允许读仓库、写 development zone、打 patch、跑测试；高风险命令逐次审批 |
| `trusted_project` | 内部工程/高级用户明确授权的通用智能体会话 | 允许 session/project 级 shell 与文件编辑；仍记录 diff、命令和 checkpoint |
| `restricted_prod` | 生产账号、真实后台、带远端写入风险任务 | 禁止 shell 和任意文件写入；仅允许经过 allowlist 的抓虾工具 |

执行层原则：

- shell / write / edit / apply_patch 是能力节点，不能从模型文本直接落地；必须产生 Gateway tool_call、permission、progress、result 和 public trace。
- 文件写入优先使用 patch/edit；整文件 write 需要说明是否新建/覆盖、旧内容摘要、diff 和回滚点。
- shell 支持长任务、超时、后台任务、kill、输出截断和后续 `task_output`，参考 Grok Build 的 bash/monitor/task_output 模型。
- 所有命令必须绑定 cwd、环境、超时、输出限制、network policy 和 denied_paths；禁止隐式读取钥匙串、浏览器 profile、token、`.env` 等敏感文件。
- 在网页自动化 harness 场景，shell 主要用于依赖探测、生成/验证脚本、运行 adapter tests、分析输出文件；浏览器真实副作用仍走 Browser Binding 和审批。

### 5.7 Memory Layer

运营记忆不是聊天缓存。它记录可复用业务事实和流程经验。

```text
OpsMemory {
  memory_id
  scope              // user | platform | adapter | task | page | field | workflow
  key
  content
  memory_type         // preference | field_knowledge | workflow | page_pattern | failure_pattern
  source_goal_id
  source_review_id
  confidence
  expires_at
  created_at
}
```

P0 仅写入低风险记忆：

- 页面/后台的公开结构摘要。
- adapter/task 的能力别名。
- 成功固化流程的公开摘要。
- 常用字段含义。
- 失败原因分类。
- 用户对智能体人格的偏好，例如“更简洁”“先给结论”“默认先找现有能力”。

禁止写入：

- API key、cookie、authorization header。
- 本地绝对路径。
- CDP WebSocket、target id、runtime token。
- 未脱敏客户、订单、联系方式等敏感明细。

记忆读取规则：

- Planner 可读取当前用户、当前平台、当前页面域名、当前 adapter/task 相关记忆。
- 每次使用记忆都要在 plan 或 review 中留可读摘要，例如“沿用上次该后台的导出入口判断”。
- 低置信记忆只能作为提示，不能直接触发副作用。
- 用户可以查看、禁用或删除记忆。

### 5.8 Review Layer

每个目标结束后生成 `OpsReview`，作为用户可读复盘和后续记忆来源。

```text
OpsReview {
  review_id
  goal_id
  plan_id
  outcome            // completed | blocked | failed | one_off_completed | solidified
  evidence_refs[]
  output_refs[]
  findings[]
  decisions[]
  persona_notes[]
  skill_trace[]
  memory_writes[]
  next_actions[]
  reusable_workflow_candidates[]
}
```

新后台接入 P0 的 review 必须说明：

- 当前页面是否可接入。
- 是否已有能力可复用。
- 若需要新 adapter，建议的 manifest/task/params/output。
- 哪些动作需要用户授权。
- 为什么不能直接执行或安装。

### 5.9 Schedule / Heartbeat Layer

定时任务和心跳是一等平台能力，主要服务“每天/每周自动抓取数据”“定时巡检价格/评价/素材状态”“长跑任务异常提醒”等运营场景。

智能体不新造一套后台调度器。实现时复用现有：

- `core/scheduler.py` / APScheduler。
- `task_schedules`、`task_instances`、`task_runs`。
- Task Center 的 schedule 创建、启停、归档、run-now。
- `data_sink.heartbeat_run` 写入 `last_seen_at`、`phase`、`current_row`、`records_count`。
- cloud job 的 `lease_id`、renew、progress 语义。

智能体新增的是目标理解、审批解释、风险复核、复盘和对话管理。

```text
OpsSchedule {
  schedule_uid           // 复用 task_schedules.schedule_uid
  goal_id
  plan_id
  capability_id
  adapter_id
  task_id
  title
  frequency             // daily | weekly
  time_of_day            // HH:mm, Asia/Shanghai / UTC+8
  weekday
  params_summary
  capability_profile_hash
  approval_id
  enabled
  next_run_at
}

OpsHeartbeatPolicy {
  schedule_uid
  stale_after_seconds
  max_silent_seconds
  expected_phase_progress[]
  on_stale             // mark_blocked | notify_user | retry_if_idempotent | require_login
  retry_policy
}

OpsRunHeartbeat {
  run_id
  schedule_uid
  instance_uid
  phase
  current_row
  records_count
  last_seen_at
  health              // healthy | slow | stale | blocked | failed | completed
}
```

定时任务创建流程：

1. 用户在对话里说“以后每天 9 点导出这个页面 / 每周一抓一次竞品价格”。
2. Planner 判断这是 `schedule_data_crawl` goal，并先确认已有 capability 是否稳定。
3. 如果能力来自现有 adapter/task，生成 schedule preview：任务、参数、频率、时间、通知、输出位置、风险。
4. 如果能力来自新后台接入，必须先完成 `solidify -> validate -> install approval`，不能直接把一次性探索设为定时。
5. 创建或启用 schedule 前必须有用户确认；高风险参数变化、能力 profile hash 变化、adapter/task schema 变化必须重新确认。
6. 每次触发创建 `task_instance` 和 `task_run`，并在对话/Task Center 中留下 trace。

心跳与看门狗规则：

- 每个长跑 run 必须定期更新 `last_seen_at` 和 `phase`；页面分页、下载、API polling、文件导出等阶段都应有 phase。
- 心跳超时只说明“当前运行不健康”，不能直接判定业务成功或失败；最终状态仍以任务引擎/output/review 为准。
- 如果检测到已有同任务运行中，本次定时触发应记录为 `skipped`，不能并发抢同一浏览器会话或同一导出目录。
- 如果浏览器登录态缺失、验证码、文件选择器、权限弹窗、站点风控导致卡住，应进入 `blocked/require_login`，在对话或 Task Center 提醒用户处理。
- 自动重试只允许用于幂等、只读、无远端写入的数据抓取；上传、发布、删除、提交等动作不得静默重试。
- 后端重启后，active run 若没有恢复依据，应标记 `stopped/orphaned` 并生成复盘，不伪装成功。

## 6. 现有能力映射

当前 65 个任务可先粗分为以下运营域：

| 域 | 示例能力 |
|---|---|
| 商品/经营数据 | Temu 商品数据、TikTok 商品分析、Shopee 商业分析、Lazada 生意参谋、Shopify 客流 |
| 评价/售后 | Temu 店铺评价/商品评价/售后、Amazon Reviews、TikTok 商品评分 |
| 价格/监控 | 京东价格导出/破价巡检、Temu 建议零售价 |
| 定时数据抓取 | 天猫 AI 测图数据定时导出、可配置 daily/weekly schedule、Task Center run-now |
| 素材/云盘 | 森马云盘下载、MOP 云盘下载、素材发布、达人视频下载 |
| AI 生产 | 天猫 AI 测图链路、森马素材生图、MOP KOL 图转视频 |
| 上新/包装 | 深绘上新、微盟商品上新、天猫包装图上传 |
| 调研 | Zara、Renner、Macy's 类目调研 |
| 批量运营动作 | 优惠券创建、批量发信、案例批量编辑 |

这些域不各自新增一堆业务专用 agent tool。它们统一进入 Capability Graph，由 planner 选择 `scripts.*`、`browser.*`、`data.*`、`author.*`、`workspace.*` 或 `shell.*` 路径。

## 7. UI 形态

核心原则：智能体对话仍是主界面。不要把 P0 做成新的运营任务工作台、仪表盘或多卡片控制台。

用户应该像现在一样在智能体对话里表达目标、确认计划、查看证据和复盘。只有当任务需要观察或操作网页时，系统才展开内置浏览器窗口；任务结束或用户收起后，界面回到对话主线。

`AgentWorkbench.vue` 可以继续作为实现文件名，但产品心智必须是“对话中的通用智能体”，不是“工作台页面”。

P0 页面结构：

| 区域 / 时机 | 形态 |
|---|---|
| 智能体对话 | 默认主界面；用户输入目标、智能体回复计划、证据、问题、审批请求和复盘 |
| Goal / Plan / Persona / Skill | 作为对话流里的紧凑内联卡片或可展开消息，不做固定页头、侧栏或常驻面板 |
| Capability Match | 在对话中说明命中的现有能力、匹配原因和不足项 |
| Explore Review | 在对话中展示页面观察结果、固化选择、风险提示和 `one_off` / `solidify` 操作 |
| Approval | 继续沿用现有 approval UI，作为对话中的确认卡片 |
| Permission | shell、写文件、patch/edit、依赖安装、网络访问等高自主动作在对话里请求 AllowOnce/AllowSession/AllowProject/Deny |
| Shell / Diff | 命令进度、长任务输出、文件 diff、checkpoint 和回滚方式以内联卡片展示 |
| Browser Workspace | 仅在 `browser.observe`、网页执行、截图证据、审批取证等浏览器任务发生时展开内置浏览器窗口 |
| Schedule | 用户要求“以后每天/每周自动导出”时，在对话里展示定时任务预览、启停、下次运行时间和 Task Center 深链 |
| Heartbeat / Watchdog | 长跑或定时任务运行时，在对话/任务中心显示最近心跳、当前 phase、是否 stale/blocked |
| Memory / Ops Review | 在任务结束时以对话复盘形式展示；可进入详情，但不作为主页面常驻模块 |
| 我的脚本 / 任务中心 | 仍是权威运行和历史详情入口；智能体对话可以深链过去，但不把用户默认带离对话 |

P0 交互规则：

- 默认只显示智能体对话，不预先展开浏览器区域。
- Planner 需要观察网页时，先在对话里说明原因，再展开内置浏览器窗口。
- Browser Workspace 绑定当前 session/turn/run，必须仍使用已有 Browser Binding 和安全事件流。
- 浏览器窗口可以由用户手动收起；收起不等于取消任务。
- shell/write/edit 不打开独立工作台；只在对话流展示权限、命令输出、diff 和结果。
- 定时任务创建、启用、停用和立即运行可以在对话中完成，但必须同步到 Task Center 权威 schedule。
- 心跳状态可以在对话里摘要展示；完整运行历史仍深链到任务中心或 run detail。
- 任务完成、阻塞或失败后，智能体在对话中给出复盘摘要；浏览器窗口可保持收起状态。
- “目标 -> 计划 -> 证据 -> 复盘”的主线必须可见，但承载方式是对话流中的结构化消息，而不是独立工作台布局。

## 8. 对话内公开思路摘要与工具链轨迹

用户说的“展示思维链和工具链”，产品上落成两类公开对象：

1. **公开思路摘要 / 决策摘要**：解释智能体为什么把用户话术识别成某个目标、为什么选择某个 skill、为什么匹配或放弃某些现有能力、为什么需要审批或人工选择。
2. **工具链轨迹**：展示真实调用了哪些工具、每个工具的目的、状态、安全参数摘要、证据引用、产物引用和审批状态。

这里展示的是可审计的运营决策摘要，不展示模型隐藏的逐 token 推理、系统提示词、内部 prompt、凭证、绝对路径、CDP target、WebSocket、runtime token 或未脱敏业务明细。

对话中允许展示：

| 类型 | 内容 | 来源 |
|---|---|---|
| Goal 识别 | “我把这句话识别为新后台接入 / 自动导出目标” | `OpsGoal` + Planner |
| Skill 选择 | “使用 `web-onboarding-skill`，因为当前是未知页面接入” | `agent_skill_runs` |
| 能力匹配 | 命中的 adapter/task、匹配原因、不足项、是否建议复用 | Capability Graph + `scripts.search` |
| 工具链轨迹 | tool name、purpose、status、safe args summary、started/completed、approval state | Gateway event + `agent_tool_calls` |
| 证据链 | event id、review id、output_ref、截图证据摘要、页面观察摘要 | Gateway DTO allowlist |
| 风险与审批 | 哪一步会读取数据、操作网页、写 artifact、安装 adapter | Risk policy + approval |
| 下一步建议 | `one_off`、`solidify`、补充参数、人工接管、稍后重试 | Review / Planner |

建议 DTO：

```text
AgentPublicTrace {
  trace_id
  session_id
  turn_id
  goal_id
  kind              // reasoning_summary | toolchain_trace | evidence_chain | approval_point
  title
  summary
  items[]
  created_at
}

AgentPublicTraceItem {
  item_id
  label
  purpose
  source            // planner | skill | capability_graph | gateway_event | tool_call | review
  status            // planned | running | completed | blocked | failed | skipped | awaiting_approval
  canonical_tool
  safe_args_summary
  evidence_refs[]
  output_refs[]
  review_refs[]
  approval_id
  risk_summary
}
```

实现规则：

- 思路摘要可以由模型生成，但必须只基于已持久化的 goal、plan、skill、capability、event、tool_call、review 和 output_ref。
- 工具链轨迹必须由 Gateway 事件、`agent_tool_calls`、approval 和 review 记录投影生成，不能由模型自由编造。
- 每个工具链 item 必须能回查到 `turn_id + event_id` 或 `tool_call_id`；没有持久记录的步骤只能显示为“计划中”，不能显示为“已完成”。
- 对话中默认展示紧凑摘要，允许展开详情；不新增常驻“工具链面板”或“思维链面板”。
- Renderer 只消费 `AgentPublicTrace` 或等价 public event DTO，不读取私有 checkpoint、worker 内存或原始 provider payload。
- 公开思路摘要不得成为权限依据；真实权限仍由 Gateway tool policy、Browser Binding、egress、approval 和 install policy 决定。

结构化消息最少包含以下类型；P0 首批必须支持前七种，schedule/heartbeat 开启后补齐后两种：

| 消息 | 触发时机 | 最低内容 |
|---|---|---|
| `reasoning_summary` | goal/plan 生成后 | 目标识别、skill 选择、能力搜索策略、需要审批点 |
| `toolchain_trace` | tool call 开始/完成/失败 | 工具名、目的、状态、安全参数摘要、证据/产物引用 |
| `capability_match_summary` | 搜索现有能力后 | 命中项、匹配依据、未满足项、是否复用 |
| `evidence_chain` | review 或任务结束时 | review_id、output_ref、截图/页面摘要、事件引用 |
| `permission_request` | shell/write/edit/destructive/network/install 前 | 工具名、摘要、影响范围、一次/会话/项目授权选项、拒绝原因 |
| `workspace_diff` | 文件写入、patch、adapter 草稿后 | 文件列表、diff stat、checkpoint、回滚方式 |
| `shell_task` | 命令执行或长任务运行中 | cwd、命令摘要、状态、输出摘要、exit code、kill/task_output |
| `schedule_summary` | 创建/更新/触发定时任务后 | schedule_uid、频率、下次运行、参数摘要、启停状态 |
| `heartbeat_summary` | 长跑任务或定时任务运行中 | run_id、phase、last_seen_at、health、stale/blocked 原因 |

## 9. 基于现有智能体架构的改造清单

结论：不需要把抓虾后端整体改写成 Grok Build 式 TypeScript 壳；但现有“工具循环 + 脚本优先提示词”的智能体骨架需要上移一层，变成“目标规划 + skill + 能力图谱 + 公开 trace + 复盘记忆”的产品级智能体。

Grok Build 和 Pi 都应作为强参考和代码来源。原则不是“看完重新造”，而是“能依赖就依赖，能适配就适配，必须重写时才重写”。

### 9.1 外部架构吸收策略

优先级：

1. **直接依赖**：稳定、可打包、可 pin 版本、许可证清晰的库，优先作为依赖接入，例如 Pi 的 provider/model/API/auth 抽象。
2. **适配封装**：外部模块能力强但边界与抓虾不同，保留其内部实现，在抓虾侧加 adapter，让 Gateway 掌权。
3. **小范围移植**：Grok Build 这类 Rust workspace 中若某个 crate 逻辑独立、Apache-2.0/NOTICE 清楚、平台成本可控，可以移植算法或结构，但必须记录来源和变更。
4. **重写**：只有当外部代码与抓虾产品边界冲突、体积过大、运行时不适配 Electron/Python/Node、或无法纳入抓虾 permission/sandbox/audit 模型时才重写。

吸收前必须过五个检查：

| 检查 | 要求 |
|---|---|
| License / NOTICE | 确认许可证、第三方 NOTICE、源码端口声明；提交中记录来源 |
| Product fit | 外部能力必须服务“通用智能体 + 网页自动化 harness + 抓虾生态适配”，不把用户困在脚本菜单 |
| Gateway boundary | 任何外部 loop/tool/memory/hook/sandbox 只能经 Gateway 权限、审计、事件和 permission 模型落地 |
| Package fit | Electron 打包体积、Windows/macOS 可用性、离线启动、升级路径可控 |
| Regression proof | 有单元/契约测试；涉及副作用时用 FakeRuntimeBridge 和独立 L2 环境验证 |

### 9.2 Grok Build 可吸收点

本地参考仓库：`/Users/xingyicheng/Documents/grok-build`。它是 Apache-2.0 的 Rust workspace，包含 agent、tools、tool runtime/types、memory、hooks、workspace、models、sampler、MCP、sandbox、plugin marketplace、compaction 等模块。README 明确其 agent 会理解代码库、编辑文件、执行 shell、搜索 web、管理长任务，并支持 headless/CI/ACP 嵌入。抓虾不采用它的 TUI/CLI 壳，但应尽量吸收它的通用 agent 内核：

| Grok Build 模块/设计 | 抓虾吸收方式 |
|---|---|
| `xai-grok-agent` 的 Markdown + YAML frontmatter agent definition | 作为抓虾 `AgentSkill` / Persona / SoulPolicy 定义文件参考：name、description、tools allowlist、skills、completionRequirement、promptMode |
| ToolDescription / ToolSearchIndex / ToolSearchResult | 参考其 tool namespace、kind、title、JSON Schema、search snapshot，完善 Capability Graph 和 toolchain trace |
| `xai-grok-memory` | 参考 SQLite、FTS/vector、chunker、watcher、query expansion、MMR 等设计；P0 先做低风险 OpsMemory，P2 再考虑 FTS/向量 |
| `xai-grok-hooks` | 参考 file-based discovery、matcher、trust、command/http runner；抓虾做受控 lifecycle hook，并允许在 trusted workspace 中触发命令 hook |
| `xai-grok-sandbox` | 参考 OS sandbox、deny profile、路径策略、child network restriction、auto-allow-bash、平台差异和真实 macOS/Linux 验证；用于 shell/write/edit 的安全底座 |
| `xai-grok-tools-api` / `xai-grok-tools` | 优先参考或适配 `read_file`、`list_dir`、`grep`、`apply_patch`、`write`、`bash`、`monitor`、`kill_task`、`task_output`、`scheduler` 等通用工具能力 |
| `xai-grok-workspace-types` | 参考 ToolDef、ToolProgress、ToolOutputChunk、PermissionRequest、AllowOnce/AllowSession/AllowProject/Deny，用于抓虾 Gateway permission/event DTO |
| `xai-grok-sampler` / shell event handling | 参考 streaming event、reasoning/text phase、tool call lifecycle、tool error recovery、long-running task；公开 trace 仍由 Gateway 投影 |
| `xai-grok-plugin-marketplace` | 参考技能/插件发现、安装、版本和信任模型；未来用于 adapter/skill registry，不绕过 install approval |
| `xai-grok-mcp` | 参考 MCP 工具发现与 schema 管理；抓虾 P0 不引入外部 MCP 写权限 |
| `xai-grok-compaction` | 参考长会话压缩策略；抓虾必须保留 event/review/output_ref 证据链，不用摘要替代事实 |

禁止或限制吸收的部分：

- TUI/CLI 作为抓虾主界面。
- 无 permission/sandbox/audit/checkpoint 的裸 shell、裸文件写入和裸编辑。
- subagent/headless coding workflow 不作为普通运营用户默认心智；但可以作为 trusted_project / CI / 内部工程模式能力。
- 绕过抓虾 Gateway 的 workspace、permission、sandbox 或 tool execution。

### 9.3 Pi 可吸收点

Pi 已在 runtime spec 中定为模型/tool loop 与多供应商参考。通用智能体平台继续沿用该策略：

| Pi 模块/设计 | 抓虾吸收方式 |
|---|---|
| `pi-agent-core` | 继续作为模型↔工具循环、Abort、事件、预算钩子和 sequential tool execution 的参考/依赖方向 |
| `pi-ai` Provider / Models / API / Auth | 继续对齐 provider、model catalog、compat、refreshModels、按需注册、多供应商路由 |
| Cross-provider handoff | 参考历史消息归一化和 provider 切换，抓虾保留 `ModelRef(provider_id, model_id)` |
| Tool schema 和 streaming compat | 继续用于 1XM/OpenAI-compatible/Anthropic-compatible 兼容层 |

Pi 的限制调整为：

- 不直接裸启用 Pi builtin `read` / `write` / `edit` / `bash`；允许在抓虾 Gateway 包装后作为 workspace/shell tool backend。
- 不复制 Pi monorepo 源码进抓虾。
- 不默认打包全部 builtin providers。
- Pi 只做 loop/provider，业务权限、审批、会话、审计、凭证、任务生命周期仍归 Gateway。

### 9.4 可以直接复用

| 资产 | 复用方式 |
|---|---|
| Gateway / SQLite 权威 | 继续作为 session、turn、event、tool_call、approval、prepared intent、explore review 的唯一事务权威 |
| `AgentService` | 复用 turn 生命周期、worker token、审批、恢复、prepared approval、Browser Binding、egress 和 terminal cleanup |
| `AgentStore` | 复用现有 `agent_sessions`、`agent_turns`、`agent_events`、`agent_tool_calls`、`agent_approvals`、`agent_prepared_intents`、`agent_explore_reviews` |
| `event_dto.py` | 继续做 public DTO allowlist；新增 trace 字段也必须经过同一清洗边界 |
| Tool Registry / Tool Harness | 复用 Gateway tool surface，并扩展为两类工具：抓虾专用工具 `scripts.*` / `browser.*` / `data.*` / `author.*`，通用工作区工具 `workspace.*` / `shell.*` |
| Adapter/task 体系 | 复用 `adapters/*/manifest.yaml`、任务引擎、输出文件、现有 capability profile 和风险策略 |
| Author tools | 复用 draft/validate/install 的 development zone、静态校验、copy/no-overwrite、hash/approval 边界 |
| Browser Workspace / Binding | 复用内置浏览器、binding、lease、screenshot/evidence、按需展开机制 |
| Agent Worker | 复用 provider 配置、模型路由、GatewayClient、tool call loop、abort/settle 协议 |
| Renderer 对话页 | 复用 `AgentWorkbench.vue`、`AgentThread`、`AgentComposer`、approval UI、result file 操作 |

### 9.5 需要重构

| 模块 | 当前问题 | 重构方向 |
|---|---|---|
| Worker orchestration | 现在偏“模型看到工具描述后自行调用” | 拆成确定性管线：goal classify -> skill select -> plan -> capability match -> execute -> review |
| `tool_harness.py` 中的 product skills | 目前更像 prompt 注入，不是可版本化 product skill | 迁到 `core/agent/skills.py` + `agent_skills/agent_skill_runs`，保留 tool 描述只做执行约束 |
| Tool permission | 现有审批更偏 adapter/install 和浏览器任务 | 扩展为通用 `PermissionRequest`：shell/write/edit/destructive/network/install 均可 AllowOnce/AllowSession/AllowProject/Deny |
| Workspace execution | 当前 author 只支持 draft/validate/install 的受控写入 | 增加 `WorkspaceService`，支持 read/list/grep/patch/write/diff/checkpoint/rollback/test command |
| Capability 发现 | `scripts.search` 可用，但缺少跨 adapter/data/browser/author 的统一图谱视角 | 建 `CapabilityGraph` facade，把现有脚本 profile、knowledge、review/install 记录统一索引 |
| `AgentService` | 已承担 session、审批、工具执行、恢复等多职责 | 增加 goal/plan/review/memory 的 service 边界；必要时拆分审批、trace、review 子服务 |
| `AgentStore` | 现有表够支撑运行，但缺少目标、计划、记忆、skill trace 的正式模型 | 增加稳定 schema；P0 可先在 events/checkpoint 兼容，但迁移路径必须明确 |
| `event_dto.py` | allowlist 已有，但还没有公开思路摘要/工具链轨迹事件类型 | 新增 public trace DTO，统一清洗 safe args、evidence refs、output refs、risk summary |
| `AgentWorkbench.vue` / `AgentThread` | 目前是对话 + step/result/approval/explore 的基础形态 | 重构为 conversation-first structured message renderer，Goal/Plan/Skill/Trace/Review 都是对话消息 |
| `agentWorkbenchState.js` | 事件投影已覆盖 message/step/tool/result/explore | 扩展为可重放 goal、plan、skill_run、capability_match、public_trace、memory_note、ops_review |
| `core/api_server.py` / `app/src/main.js` | agent IPC/API 已经可用，但文件职责过大 | 新增路由和 IPC 时优先抽小模块，避免继续把智能体平台逻辑塞进大文件 |

### 9.6 需要重写或新增

| 新模块 | 责任 |
|---|---|
| `core/agent/goals.py` | 目标识别、goal 状态、success criteria、domain/object/outcome 模型 |
| `core/agent/planner.py` | 从 goal + memory + capability graph 生成可见 plan 和 approval points |
| `core/agent/skills.py` | Skill registry、版本、触发规则、procedure、evidence requirements、skill run 记录 |
| `core/agent/capability_graph.py` | 能力图谱构建、检索、匹配解释、reliability score、capability evidence |
| `core/agent/persona.py` | 人格偏好和表达策略；只影响协作方式，不改变权限 |
| `core/agent/soul_policy.py` | 证据优先、审批尊重、不伪装成功、能力沉淀等硬原则检查 |
| `core/agent/memory.py` | 运营记忆写入、读取、置信度、过期、脱敏、用户查看/禁用/删除 |
| `core/agent/review.py` | `OpsReview` 生成、证据聚合、next actions、memory candidates |
| `core/agent/public_trace.py` | 对话内公开思路摘要、工具链轨迹、证据链 DTO 和投影规则 |
| `core/agent/trust.py` | TrustProfile、permission policy、risk classification、AllowOnce/AllowSession/AllowProject |
| `core/agent/workspace.py` | 工作区 root、denied paths、checkpoint、diff、rollback、file operation wrapper |
| `core/agent/shell.py` | shell 命令执行、长任务、输出截断、kill/task_output、env/network policy |
| `app/agent-worker/src/goalPlanner.mjs` | Worker 侧 goal/plan 协调客户端；调用 Gateway 权威接口，不私存状态 |
| `app/agent-worker/src/skillSelector.mjs` | Worker 侧 skill 选择和版本回传 |
| `app/agent-worker/src/opsReview.mjs` | Worker 侧复盘文本生成，但 evidence/trace 权威仍来自 Gateway |
| Renderer inline components | `AgentInlineTraceCard`、`AgentInlineSkillCard`、`AgentInlineCapabilityCard`、`AgentInlineOpsReview` 等 |

### 9.7 明确不重写

- 不把现有 Python/FastAPI 后端整体迁到 TypeScript。
- 不重写 adapter/task 运行体系。
- 不重写 Browser Workspace 为 Playwright-only。
- 不把 `scripts.search/inspect/run` 拆成每个 adapter 一个 tool。
- 不用模型文本替代 Gateway 事件、审批、任务状态和输出引用。
- 不重新实现 Grok Build / Pi 已经成熟且可安全吸收的 provider、tool schema、agent definition、memory index、hook/sandbox 抽象；优先依赖或适配。

## 10. 后端落点

建议新增模块：

```text
core/agent/goals.py
core/agent/capability_graph.py
core/agent/planner.py
core/agent/memory.py
core/agent/persona.py
core/agent/soul_policy.py
core/agent/skills.py
core/agent/review.py
core/agent/public_trace.py
core/agent/schedules.py
core/agent/heartbeat.py
core/agent/trust.py
core/agent/workspace.py
core/agent/shell.py
```

建议扩展：

```text
core/agent/service.py
core/agent/store.py
core/agent/event_dto.py
core/agent/capabilities/scripts.py
core/agent/capabilities/knowledge.py
core/agent/capabilities/author.py
core/scheduler.py
core/data_sink.py
core/agent/workspace_tools.py
core/agent/shell_tools.py
```

Worker 侧建议新增：

```text
app/agent-worker/src/goalPlanner.mjs
app/agent-worker/src/capabilityGraphClient.mjs
app/agent-worker/src/skillSelector.mjs
app/agent-worker/src/personaPolicy.mjs
app/agent-worker/src/opsReview.mjs
app/agent-worker/src/schedulePlanner.mjs
app/agent-worker/src/permissionClient.mjs
app/agent-worker/src/workspaceClient.mjs
```

Renderer 侧建议复用和扩展：

```text
app/src/renderer/views/AgentWorkbench.vue                  // 对话主界面
app/src/renderer/views/BrowserWorkspace.vue                 // 按需展开的内置浏览器
app/src/renderer/components/AgentInlineGoalCard.vue         // 对话内目标摘要
app/src/renderer/components/AgentInlinePlanCard.vue         // 对话内计划摘要
app/src/renderer/components/AgentInlineCapabilityCard.vue   // 对话内能力匹配
app/src/renderer/components/AgentInlineExploreReview.vue    // 对话内探查 review
app/src/renderer/components/AgentInlineOpsReview.vue        // 对话内任务复盘
app/src/renderer/components/AgentInlineMemoryNote.vue       // 对话内记忆引用/写入说明
app/src/renderer/components/AgentInlineTraceCard.vue        // 对话内公开思路摘要/工具链轨迹
app/src/renderer/components/AgentInlineScheduleCard.vue     // 对话内定时任务摘要/启停/下次运行
app/src/renderer/components/AgentInlineHeartbeatCard.vue    // 对话内运行心跳/卡住状态
app/src/renderer/components/AgentInlinePermissionCard.vue   // 对话内 shell/write/edit 权限确认
app/src/renderer/components/AgentInlineDiffCard.vue         // 对话内文件变更 diff/checkpoint
app/src/renderer/components/AgentInlineShellCard.vue        // 对话内 shell 命令进度/输出/长任务
```

不建议新增 `AgentGoalHeader`、`Persona Strip`、`Memory Panel` 这类常驻工作台模块；这些信息应进入对话消息或可展开详情。

## 11. 数据表建议

SQLite 仍是权威存储。

```text
agent_goals
  goal_id, session_id, turn_id, domain, user_text, status, payload_json, created_at, updated_at

agent_plans
  plan_id, goal_id, status, payload_json, created_at, updated_at

agent_capabilities
  capability_id, source, adapter_id, task_id, platform, domains_json, actions_json,
  input_schema_json, output_schema_json, risk_json, profile_hash, reliability_score, updated_at

agent_memories
  memory_id, scope, key, memory_type, content_json, source_goal_id, source_review_id,
  confidence, expires_at, created_at

agent_personas
  persona_id, display_name, tone, domain_focus, config_json, created_at, updated_at

agent_skills
  skill_id, name, domain, version, trigger_json, procedure_json, safety_json, enabled, updated_at

agent_skill_runs
  skill_run_id, skill_id, version, goal_id, plan_id, status, evidence_json, created_at

agent_ops_reviews
  review_id, goal_id, plan_id, outcome, payload_json, created_at

agent_public_traces
  trace_id, session_id, turn_id, goal_id, kind, title, summary,
  payload_json, created_at

agent_trust_profiles
  trust_profile_id, session_id, mode, workspace_root, writable_roots_json,
  denied_paths_json, shell_policy, network_policy, destructive_policy,
  checkpoint_policy, created_at, updated_at

agent_permissions
  permission_id, session_id, turn_id, tool_call_id, tool_name, summary,
  input_summary_json, destructive, decision, scope, decided_by, expires_at, created_at

agent_workspace_checkpoints
  checkpoint_id, session_id, goal_id, root, git_head, diff_stat_json,
  files_json, reason, created_at

agent_workspace_changes
  change_id, checkpoint_id, tool_call_id, path, operation, old_hash,
  new_hash, lines_added, lines_removed, diff_ref, created_at

agent_shell_tasks
  shell_task_id, session_id, turn_id, tool_call_id, cwd, command_summary,
  status, started_at, completed_at, exit_code, output_ref, truncated

task_schedules                      // existing; Task Center 权威定时任务
  schedule_uid, adapter_id, task_id, title, enabled, frequency, time_of_day,
  weekday, params_json, notify_channel, notify_template, last_run_id,
  last_instance_uid, last_status, last_error, last_triggered_at, archived

task_runs                           // existing; run heartbeat 基础
  id, adapter_id, task_id, status, last_seen_at, phase, current_row,
  records_count, run_uid, browser_binding_id

agent_schedule_bindings
  binding_id, schedule_uid, goal_id, plan_id, capability_id, skill_id,
  capability_profile_hash, approval_id, heartbeat_policy_json,
  created_at, updated_at

agent_heartbeat_reviews
  heartbeat_review_id, schedule_uid, run_id, instance_uid, health,
  stale_after_seconds, last_seen_at, finding_json, created_at
```

P0 可以先用 existing event/checkpoint payload 承载 goal/plan/review/public trace、permission、workspace change 和 shell task，再在迁移中落正式表；但 schema 设计必须从一开始稳定，避免后续难以迁移。

定时任务优先复用现有 `task_schedules` 和 `task_runs`，不要复制一套并行 scheduler schema。`agent_schedule_bindings` 只保存智能体目标、能力、审批和心跳策略的绑定关系。

## 12. 安全边界

- Gateway/SQLite 是唯一权威。
- Worker 只负责模型循环、规划和工具编排，不直连 CDP、磁盘、shell 或 adapter 目录；shell/文件操作必须经 Gateway workspace/shell tools。
- shell、文件写入、patch/edit、依赖安装、测试运行是允许能力，但必须绑定 TrustProfile、PermissionRequest、workspace root、denied paths、checkpoint、public trace 和 tool result。
- `operator_safe` 默认不开放 shell；`developer_workspace` 和 `trusted_project` 可开放 shell/write/edit，且支持 AllowOnce、AllowSession、AllowProject、Deny。
- 对 `.env`、浏览器 profile、keychain、SSH key、API token、cookie、系统目录、生产导出目录等敏感路径默认 deny；需要显式 allowlist 才能读写。
- shell 命令必须限制 cwd、环境变量、超时、输出大小和网络策略；长任务必须可 kill，可读取 task_output，不得无限静默运行。
- 文件写入前后必须生成 checkpoint/diff；覆盖已有文件时必须能解释 old/new、变更行数和回滚方式。
- `author.install_adapter` 必须等待人工审批，且批准后复验服务端 hash。
- `solidify` 必须在 development zone，不能在普通运营模式静默开启。
- `browser.observe` 默认只读；点击、输入、下载、提交必须走明确 tool 和审批边界。
- `data.preview_table` 和 `data.summarize_output` 读取的内容进入模型前必须经过 egress policy。
- 复盘和记忆只保存公开、脱敏、可复用的信息。
- Persona 只能影响表达方式和默认协作习惯，不能降低审批、egress、安装、浏览器控制等安全边界。
- Skill 只能影响规划和证据要求，不能绕过 Gateway tool allowlist。
- 对话内“思路摘要”只能展示公开决策依据，不展示模型隐藏逐步推理、系统提示词、provider 原始 payload、凭证、绝对路径、CDP/WebSocket/token。
- 工具链轨迹只能由 Gateway 事件和 tool_call/approval/output/review 记录生成，不能由模型自由补写“已执行”状态。
- 定时任务创建、启用、参数修改、立即运行必须由 Gateway/Task Center 权威 API 落库；智能体不能只在聊天记忆中“约定定时执行”。
- 定时任务执行前必须复核 capability profile hash、adapter/task schema、风险等级和必要登录态；变化时 fail closed 并要求重新确认。
- 定时任务只默认允许只读数据抓取/导出/分析；远端写入、上传、发布、删除、提交等动作不得静默定时执行。
- 心跳 stale 只能触发 blocked/notify/review；不能让模型口头把 stale run 标成成功。
- 自动重试必须绑定幂等策略和 retry limit；非幂等任务只能提醒用户或等待人工处理。
- 后端重启、Worker 崩溃、取消、interrupt 后必须清理 approval、token、attachment、prepared intent。

## 13. 实施分期

### P0：新后台接入标杆

- 增加 `OpsGoal`、`OpsPlan`、`OpsReview` 最小模型。
- 增加 `AgentPublicTrace` 最小 DTO，用于展示公开思路摘要和工具链轨迹。
- 生成基础 Capability Graph。
- 增加默认运营人格和灵魂策略。
- 增加 P0 skill registry，并默认启用 `general-agent-skill`、`web-onboarding-skill`、`crawshrimp-adapter-skill`、`web-automation-skill`。
- 增加最小 TrustProfile、PermissionRequest、workspace read/grep/apply_patch/write/diff、shell.exec contract；P0 至少在 `developer_workspace` 中可用于 adapter 草稿、校验和测试。
- 将“这个页面以后要能自动导出”识别为 onboarding goal。
- 串起 skill selection -> observe -> knowledge/search -> capability match -> explore review -> one_off/solidify。
- 固化路径复用现有 author tools 和审批。
- UI 保持智能体对话为主；Goal、Plan、Skill、Capability Match、公开思路摘要、工具链轨迹、Permission、Shell、Diff、Explore Review、Memory、Ops Review 以对话内结构化消息呈现；只有浏览器任务发生时才展开内置浏览器窗口。

### P1：通用工作区自主权

- 对齐 Grok Build 的 workspace/tool/sandbox 思路，完善 `workspace.*` 和 `shell.*` 工具。
- 支持 AllowOnce、AllowSession、AllowProject、Deny 权限流。
- 支持 shell 长任务、输出流、后台任务、kill、task_output、超时、输出截断。
- 支持 checkpoint、diff、rollback、文件变更审计。
- 支持受控 hook：pre-tool、post-tool、pre-install、post-review；hook 可以是 command/http，但必须受 trust profile 管理。
- 支持 trusted_project 模式，让高级用户把抓虾当作通用智能体使用。

### P2：运营记忆

- 记录成功 explore review、adapter aliases、字段解释、失败分类。
- Planner 使用 memory 降低重复追问。
- 复盘卡支持“记住这个流程/别再这样做/下次默认此参数”。
- 支持用户调整人格偏好，例如“更简洁”“更解释原因”“更主动建议沉淀”。

### P3：定时数据抓取与心跳

- 支持用户在对话中说“以后每天/每周自动导出”，智能体生成 schedule preview。
- 复用现有 `task_schedules`、APScheduler、Task Center 和 run-now。
- 增加 `scheduled-data-crawl-skill`，只允许稳定 capability 进入定时。
- 每次 schedule 触发创建 `task_instance/task_run`，并把 run_id/output_ref/review 关联回 goal。
- 使用 `last_seen_at/phase/current_row/records_count` 生成 heartbeat summary。
- Watchdog 识别 stale、skipped、require_login、blocked、failed、completed。
- 支持定时任务启用/停用/立即运行/查看下次运行时间的对话内卡片。

### P4：多能力组合任务

- 支持一个 goal 下多个 scripts/data/browser 步骤。
- 支持导出结果后自动分析，生成带 evidence 的运营结论。
- 支持 blocked 状态恢复。

### P5：更多业务智能体

- 商品/SKU 经营诊断。
- 素材/云盘/AI 生产。
- 评价/售后复盘。
- 定时监控和自动报告。

## 14. 验收计划

### 单元/契约

- Capability Graph 从 20 个 adapter、65 个任务生成稳定节点。
- Planner 对新后台接入话术生成固定 P0 plan。
- Skill selector 对新后台接入选择 `web-onboarding-skill`，并记录 skill version。
- 默认 persona/soul policy 不改变 tool allowlist、审批和 egress 结果。
- `one_off` 不写 artifact。
- `solidify` 在非 development zone fail closed。
- Review DTO 剥离路径、CDP、WebSocket、token、凭证。
- Public Trace DTO 剥离隐藏推理、系统提示词、provider payload、路径、CDP、WebSocket、token、凭证。
- Toolchain trace 的 completed/failed 状态必须来自 `agent_tool_calls` 或 Gateway event，不能来自模型文本。
- Memory 写入拒绝敏感字段。
- Memory 读取低置信内容时不能触发副作用。
- TrustProfile 能区分 `operator_safe`、`developer_workspace`、`trusted_project`、`restricted_prod`，并影响 shell/write/edit 权限。
- PermissionRequest 支持 AllowOnce、AllowSession、AllowProject、Deny；拒绝后工具不能执行。
- `workspace.apply_patch` / `workspace.write_file` 生成 checkpoint、diff stat、workspace change 记录。
- `shell.exec` 绑定 cwd、env、timeout、output limit、network policy；输出被截断时有 output_ref 或 task_output 后续读取。
- denied paths 覆盖 `.env`、密钥、浏览器 profile、token/cookie、系统目录；默认不能被 shell 或文件工具绕过。
- Schedule planner 只允许已验证 capability 创建定时任务；一次性 explore review 不能直接定时。
- Schedule create/patch 会复核 frequency、time_of_day、weekday、params、capability profile hash。
- Heartbeat policy 能把超时 run 标为 stale/blocked，而不是 completed。
- Retry policy 对非幂等能力 fail closed。

### 集成

- FakeRuntimeBridge 跑通 observe -> review -> one_off。
- FakeRuntimeBridge 跑通 observe -> review -> solidify -> draft -> validate -> install approval pending。
- 事件流能还原 skill trace、persona notes、memory writes、public reasoning summary、toolchain trace。
- cancel/interrupt/recovery 后无 dangling 状态。
- Renderer 能从事件重放出 Goal/Plan/Review 卡片。
- Renderer 能从事件重放出对话内 Trace 卡片；收起/展开不影响任务状态。
- FakeRuntimeBridge 跑通 permission request -> allow once -> shell.exec -> shell_task trace -> result。
- FakeRuntimeBridge 跑通 workspace.apply_patch -> diff card -> rollback checkpoint。
- `operator_safe` 下 shell/write/edit 请求被拦截；`developer_workspace` 下同请求可审批执行。
- FakeRuntimeBridge 跑通 schedule preview -> approval -> create task_schedule -> run-now -> heartbeat -> review。
- 定时任务触发时若同任务已 active，记录 skipped review，不并发抢浏览器。
- 心跳超时生成 heartbeat review，并在对话/Task Center 中显示 blocked/stale。
- 后端重启后 orphaned active run 不伪装成功，能生成可复盘状态。

### L2 边界

真实浏览器 L2 不作为 P0 自动测试默认项。若运行，必须使用独立端口、独立 data_root、独立 Electron user-data，且不复用正在运行的开发前后端。必须由用户明确提供安全页面、账号、allowlist 和执行授权。shell/workspace L2 还必须使用临时仓库或独立 worktree、临时 HOME/环境变量、明确 denied paths、可删除测试输出目录。定时任务 L2 还必须使用短周期测试 schedule、明确的测试输出目录和可清理的测试账号/页面。

## 15. 决策

1. 抓虾主产品继续使用自己的桌面壳和 Gateway，不使用 Grok Build 作为主壳；但智能体内核要尽量贴近 Grok Build 的通用 agent/tool/workspace/sandbox 能力。
2. 现有脚本体系升级为 Capability Graph，而不是继续扩脚本菜单；通用 workspace/shell/file tools 也进入 Capability Graph。
3. 首个标杆场景从“SKU 经营诊断”改为“新后台接入”。
4. 智能体必须有记忆、人格、灵魂、skills 和自主工作区能力，但这些能力不能绕过安全边界。
5. P0 重点验证真正智能体链路：目标、人格/灵魂策略、skill、计划、公开思路摘要、工具链轨迹、权限请求、shell/文件工具、观察、知识、能力匹配、review、固化、审批、记忆、复盘。
6. UI 以智能体对话为主，不做独立运营工作台；内置浏览器只在执行浏览器任务时按需展开。
7. 所有真实副作用继续走 Gateway 权限、permission、审批、sandbox、checkpoint 和审计；Gateway 是放权的控制面，不是限制智能体能力的借口。
8. 允许重构现有智能体架构，但重构目标是通用 agent loop + goal/skill/memory/review/workspace 平台；不是把后端整体改写成另一个壳。
9. 定时数据抓取与心跳是平台一等能力；实现必须复用现有 Task Schedule / Task Center / `task_runs` heartbeat 底座。
10. shell、文件读写、patch/edit、长任务、hook、sandbox 是通用智能体一等能力；实现应优先参考 Grok Build，而不是重造弱化版。

## 16. 给实施计划的边界

实施计划必须先做 P0 新后台接入和最小通用工作区能力，不得同时展开 SKU 诊断、AI 生产、定时监控等 P2/P3/P4/P5 业务能力。P0 需要落下 TrustProfile、PermissionRequest、workspace/shell DTO 和基础工具契约；需要为 schedule/heartbeat 预留 DTO/schema 边界，但不要求一次实现完整定时抓取。

每个实现项必须保留以下原则：

- 能力节点可解释。
- 人格稳定但不越权。
- 灵魂原则可审计。
- Skill 使用可追踪。
- shell/write/edit 是可授权能力，不是被永久禁用的能力。
- 权限可以放宽到 session/project，但必须可撤销、可审计、可回滚。
- 计划可见。
- 公开思路摘要可审计。
- 工具链轨迹来自 Gateway 记录。
- 证据可追溯。
- 复盘可保存。
- 记忆可查看和删除。
- 定时任务可启停、可复盘、可追溯。
- 心跳能发现卡住，不能伪造成成功。
- 固化需审批。
- 失败不伪装成功。
