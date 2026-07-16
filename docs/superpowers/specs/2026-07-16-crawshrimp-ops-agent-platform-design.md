# 抓虾产品内运营智能体平台方案

| 项 | 内容 |
|---|---|
| 文档 ID | `crawshrimp-ops-agent-platform` |
| 日期 | 2026-07-16 |
| 分支 | `codex/agent-browser-workspace` |
| 状态 | 定稿；进入实施计划前需用户复核 |
| 首个标杆场景 | 新后台接入：把未知页面沉淀为可复用抓虾导出能力 |
| 核心体验要求 | 有记忆、有人格、有灵魂、会使用和沉淀 skills |

## 1. 结论

抓虾智能体应定位为产品内的运营任务智能体平台，而不是脚本搜索器、脚本菜单增强，或外部 coding-agent 壳。

用户输入的是运营目标，例如“这个页面以后要能自动导出”，系统负责观察页面、搜索历史知识、判断现有能力是否可复用、形成探查 review、让用户选择单次处理或固化，最后在审批后把可靠流程沉淀成抓虾 adapter/task。

现有 adapter/task 仍是核心资产，但它们在新平台中是 `Capability`，不是产品心智。平台心智从“我知道要跑哪个脚本”升级为“我知道要完成哪个运营目标”。

智能体必须具备四个产品特征：

- **记忆**：能记住运营上下文、历史任务、用户偏好、页面经验和已沉淀流程，并在后续任务中主动复用。
- **人格**：有稳定、可感知的交互风格，像一个可靠运营同事，而不是每次随机口吻的工具调用器。
- **灵魂**：有一组不可随意漂移的工作原则，例如证据优先、不伪装成功、尊重审批、帮助用户沉淀能力。
- **Skills**：能按任务选择合适技能包，遵守技能步骤完成网页观察、脚本固化、数据分析，并把成功流程反向沉淀成新 skill 或 adapter 经验。

## 2. 背景

当前分支已具备智能体底座：

- `scripts.search -> scripts.inspect -> scripts.run` 可调用现有任务引擎。
- `browser.observe`、Browser Workspace、CDP binding 可观察网页并展示执行过程。
- `author.draft_adapter -> author.validate_adapter -> author.install_adapter` 可在受控开发区写入、校验、审批安装 adapter。
- `data.list_outputs`、`data.preview_table`、`data.summarize_output` 可基于 `output_ref` 分析导出结果。
- Gateway/SQLite 是会话、turn、事件、审批、附件、worker token、prepared intent 的唯一事务权威。

当前脚本资产约为 20 个 adapter、65 个任务，覆盖 Temu、天猫、Shopee、TikTok、Shein、Lazada、速卖通、京东、唯品会、森马云盘、MOP、PLM、Amazon、跨境调研、微盟等场景。继续把这些能力堆成菜单会增加使用负担；需要上移到运营目标层。

## 3. 产品目标

### 3.1 一句话目标

在抓虾桌面产品内构建“目标驱动”的运营智能体平台：智能体理解用户业务目标，自动规划、匹配能力、执行、观察、分析、复盘，并把成功探索沉淀为可复用能力。

### 3.2 成功标准

| 标准 | 说明 |
|---|---|
| 目标输入 | 用户可以用业务话术发起任务，不需要知道 adapter/task 名称 |
| 能力匹配 | 系统能解释为什么选择某些现有脚本、数据工具、浏览器工具或 author 工具 |
| 可控执行 | 所有副作用继续走 Gateway、审批、Browser Binding、任务中心 |
| 证据闭环 | 结论必须引用 event、review、output_ref、截图、页面观察或运行结果 |
| 可复盘 | 任务结束后自动生成 review，说明达成情况、阻塞点、产物和下一步 |
| 可沉淀 | 一次性网页探索可被用户选择固化为 adapter，但不能绕过校验和审批 |

### 3.3 非目标

- 不把 Grok Build、Pi、Codex、Hermes 等外部 CLI/TUI 壳嵌为抓虾主界面。
- 不整体重写 Python/FastAPI 后端。
- 不替代“我的脚本 / 任务中心”的权威运行面。
- 不给运营智能体开放 shell、任意文件读写、任意 JS eval、任意 CDP 命令。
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

P0 必备 skills：

| Skill | 用途 | 关系 |
|---|---|---|
| `web-onboarding-skill` | 新后台页面观察、判断导出路径、形成 explore review | 驱动首个标杆场景 |
| `crawshrimp-adapter-skill` | 生成 manifest/task/script 草稿并解释校验要求 | 约束 `author.*` 路径 |
| `web-automation-skill` | 选择 API-first、DOM、下载、分页、表格读取等网页操作策略 | 约束观察和一次性操作 |
| `data-analysis-skill` | 基于 output_ref 做表格预览、摘要、诊断和报告 | 服务后续 P2/P3 |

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
  source             // adapter_task | data_tool | browser_tool | author_tool | ai_tool | knowledge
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
| 状态 | turn/session/event/approval/attachment/prepared intent |

Renderer 和 Worker 不得保存或回写私有运行时对象。公开事件必须经过 DTO allowlist。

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

## 6. 现有能力映射

当前 65 个任务可先粗分为以下运营域：

| 域 | 示例能力 |
|---|---|
| 商品/经营数据 | Temu 商品数据、TikTok 商品分析、Shopee 商业分析、Lazada 生意参谋、Shopify 客流 |
| 评价/售后 | Temu 店铺评价/商品评价/售后、Amazon Reviews、TikTok 商品评分 |
| 价格/监控 | 京东价格导出/破价巡检、Temu 建议零售价 |
| 素材/云盘 | 森马云盘下载、MOP 云盘下载、素材发布、达人视频下载 |
| AI 生产 | 天猫 AI 测图链路、森马素材生图、MOP KOL 图转视频 |
| 上新/包装 | 深绘上新、微盟商品上新、天猫包装图上传 |
| 调研 | Zara、Renner、Macy's 类目调研 |
| 批量运营动作 | 优惠券创建、批量发信、案例批量编辑 |

这些域不各自新增一堆 agent tool。它们统一进入 Capability Graph，由 planner 选择 `scripts.*` 或 `author.*` 路径。

## 7. UI 形态

核心原则：智能体对话仍是主界面。不要把 P0 做成新的运营任务工作台、仪表盘或多卡片控制台。

用户应该像现在一样在智能体对话里表达目标、确认计划、查看证据和复盘。只有当任务需要观察或操作网页时，系统才展开内置浏览器窗口；任务结束或用户收起后，界面回到对话主线。

`AgentWorkbench.vue` 可以继续作为实现文件名，但产品心智必须是“对话中的运营智能体”，不是“工作台页面”。

P0 页面结构：

| 区域 / 时机 | 形态 |
|---|---|
| 智能体对话 | 默认主界面；用户输入目标、智能体回复计划、证据、问题、审批请求和复盘 |
| Goal / Plan / Persona / Skill | 作为对话流里的紧凑内联卡片或可展开消息，不做固定页头、侧栏或常驻面板 |
| Capability Match | 在对话中说明命中的现有能力、匹配原因和不足项 |
| Explore Review | 在对话中展示页面观察结果、固化选择、风险提示和 `one_off` / `solidify` 操作 |
| Approval | 继续沿用现有 approval UI，作为对话中的确认卡片 |
| Browser Workspace | 仅在 `browser.observe`、网页执行、截图证据、审批取证等浏览器任务发生时展开内置浏览器窗口 |
| Memory / Ops Review | 在任务结束时以对话复盘形式展示；可进入详情，但不作为主页面常驻模块 |
| 我的脚本 / 任务中心 | 仍是权威运行和历史详情入口；智能体对话可以深链过去，但不把用户默认带离对话 |

P0 交互规则：

- 默认只显示智能体对话，不预先展开浏览器区域。
- Planner 需要观察网页时，先在对话里说明原因，再展开内置浏览器窗口。
- Browser Workspace 绑定当前 session/turn/run，必须仍使用已有 Browser Binding 和安全事件流。
- 浏览器窗口可以由用户手动收起；收起不等于取消任务。
- 任务完成、阻塞或失败后，智能体在对话中给出复盘摘要；浏览器窗口可保持收起状态。
- “目标 -> 计划 -> 证据 -> 复盘”的主线必须可见，但承载方式是对话流中的结构化消息，而不是独立工作台布局。

## 8. 后端落点

建议新增模块：

```text
core/agent/goals.py
core/agent/capability_graph.py
core/agent/planner.py
core/agent/memory.py
core/agent/persona.py
core/agent/skills.py
core/agent/review.py
```

建议扩展：

```text
core/agent/service.py
core/agent/store.py
core/agent/event_dto.py
core/agent/capabilities/scripts.py
core/agent/capabilities/knowledge.py
core/agent/capabilities/author.py
```

Worker 侧建议新增：

```text
app/agent-worker/src/goalPlanner.mjs
app/agent-worker/src/capabilityGraphClient.mjs
app/agent-worker/src/skillSelector.mjs
app/agent-worker/src/personaPolicy.mjs
app/agent-worker/src/opsReview.mjs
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
```

不建议新增 `AgentGoalHeader`、`Persona Strip`、`Memory Panel` 这类常驻工作台模块；这些信息应进入对话消息或可展开详情。

## 9. 数据表建议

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
```

P0 可以先用 existing event/checkpoint payload 承载 goal/plan/review，再在迁移中落正式表；但 schema 设计必须从一开始稳定，避免后续难以迁移。

## 10. 安全边界

- Gateway/SQLite 是唯一权威。
- Worker 只负责模型循环、规划和工具编排，不直连 CDP、磁盘、shell 或 adapter 目录。
- `author.install_adapter` 必须等待人工审批，且批准后复验服务端 hash。
- `solidify` 必须在 development zone，不能在普通运营模式静默开启。
- `browser.observe` 默认只读；点击、输入、下载、提交必须走明确 tool 和审批边界。
- `data.preview_table` 和 `data.summarize_output` 读取的内容进入模型前必须经过 egress policy。
- 复盘和记忆只保存公开、脱敏、可复用的信息。
- Persona 只能影响表达方式和默认协作习惯，不能降低审批、egress、安装、浏览器控制等安全边界。
- Skill 只能影响规划和证据要求，不能绕过 Gateway tool allowlist。
- 后端重启、Worker 崩溃、取消、interrupt 后必须清理 approval、token、attachment、prepared intent。

## 11. 实施分期

### P0：新后台接入标杆

- 增加 `OpsGoal`、`OpsPlan`、`OpsReview` 最小模型。
- 生成基础 Capability Graph。
- 增加默认运营人格和灵魂策略。
- 增加 P0 skill registry，并默认启用 `web-onboarding-skill`、`crawshrimp-adapter-skill`、`web-automation-skill`。
- 将“这个页面以后要能自动导出”识别为 onboarding goal。
- 串起 skill selection -> observe -> knowledge/search -> capability match -> explore review -> one_off/solidify。
- 固化路径复用现有 author tools 和审批。
- UI 保持智能体对话为主；Goal、Plan、Skill、Capability Match、Explore Review、Memory、Ops Review 以对话内结构化消息呈现；只有浏览器任务发生时才展开内置浏览器窗口。

### P1：运营记忆

- 记录成功 explore review、adapter aliases、字段解释、失败分类。
- Planner 使用 memory 降低重复追问。
- 复盘卡支持“记住这个流程/别再这样做/下次默认此参数”。
- 支持用户调整人格偏好，例如“更简洁”“更解释原因”“更主动建议沉淀”。

### P2：多能力组合任务

- 支持一个 goal 下多个 scripts/data/browser 步骤。
- 支持导出结果后自动分析，生成带 evidence 的运营结论。
- 支持 blocked 状态恢复。

### P3：更多业务智能体

- 商品/SKU 经营诊断。
- 素材/云盘/AI 生产。
- 评价/售后复盘。
- 定时监控和自动报告。

## 12. 验收计划

### 单元/契约

- Capability Graph 从 20 个 adapter、65 个任务生成稳定节点。
- Planner 对新后台接入话术生成固定 P0 plan。
- Skill selector 对新后台接入选择 `web-onboarding-skill`，并记录 skill version。
- 默认 persona/soul policy 不改变 tool allowlist、审批和 egress 结果。
- `one_off` 不写 artifact。
- `solidify` 在非 development zone fail closed。
- Review DTO 剥离路径、CDP、WebSocket、token、凭证。
- Memory 写入拒绝敏感字段。
- Memory 读取低置信内容时不能触发副作用。

### 集成

- FakeRuntimeBridge 跑通 observe -> review -> one_off。
- FakeRuntimeBridge 跑通 observe -> review -> solidify -> draft -> validate -> install approval pending。
- 事件流能还原 skill trace、persona notes、memory writes。
- cancel/interrupt/recovery 后无 dangling 状态。
- Renderer 能从事件重放出 Goal/Plan/Review 卡片。

### L2 边界

真实浏览器 L2 不作为 P0 自动测试默认项。若运行，必须使用独立端口、独立 data_root、独立 Electron user-data，且不复用正在运行的开发前后端。必须由用户明确提供安全页面、账号、allowlist 和执行授权。

## 13. 决策

1. 抓虾主产品继续使用自己的桌面壳和 Gateway，不使用 Grok Build 作为主壳。
2. 现有脚本体系升级为 Capability Graph，而不是继续扩脚本菜单。
3. 首个标杆场景从“SKU 经营诊断”改为“新后台接入”。
4. 智能体必须有记忆、人格、灵魂和 skills，但这些能力不能绕过安全边界。
5. P0 重点验证真正智能体链路：目标、人格/灵魂策略、skill、计划、观察、知识、能力匹配、review、固化、审批、记忆、复盘。
6. UI 以智能体对话为主，不做独立运营工作台；内置浏览器只在执行浏览器任务时按需展开。
7. 所有真实副作用继续走现有 Gateway 权限和审批。

## 14. 给实施计划的边界

实施计划必须先做 P0 新后台接入，不得同时展开 SKU 诊断、AI 生产、定时监控等 P1/P2/P3 能力。

每个实现项必须保留以下原则：

- 能力节点可解释。
- 人格稳定但不越权。
- 灵魂原则可审计。
- Skill 使用可追踪。
- 计划可见。
- 证据可追溯。
- 复盘可保存。
- 记忆可查看和删除。
- 固化需审批。
- 失败不伪装成功。
