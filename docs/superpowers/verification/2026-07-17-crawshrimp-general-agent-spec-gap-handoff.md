# Crawshrimp General Agent Spec Gap Handoff

**日期：** 2026-07-17
**分支：** `codex/agent-browser-workspace`
**工作树：** `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
**当前本地 HEAD：** `a0884de3 feat(agent): extend general agent autonomy substrate`
**交接目的：** 给下一位 agent / 下一次会话接手，继续把“抓虾通用运营智能体平台”从工具底座推进到 spec 要求的产品级智能体闭环。

## 0. 先读结论

当前分支已经完成了一层真实的通用智能体底座：`TrustProfile`、`PermissionRequest`、workspace 读写/patch/diff、shell 前后台任务、memory/persona/soul bootstrap、schedule/heartbeat agent-facing tools，以及 renderer 侧 permission/shell/diff 等基础卡片都已接入。

但它还没有完全达到 `docs/superpowers/specs/2026-07-16-crawshrimp-ops-agent-platform-design.md` 里的目标。现在更准确的状态是：

> “工具底座 + 安全边界 + 部分 UI 卡片 + memory/schedule/shell 雏形已经有了；但目标规划、能力图谱、公开 trace、运营记忆、任务复盘、定时心跳产品闭环还没完全完成。”

下一位 agent 不要把 P1-P3 计划文档中的 checkbox 当作最终产品验收。需要以当前代码、spec 和测试重新对照。

## 1. 接手前必须核实

在写代码前先执行：

```bash
git status --short --branch
git rev-parse HEAD
git reflog -5
ps -eo pid,ppid,command | grep -F ".worktrees/agent-browser-workspace" | grep -v grep || true
```

如果 HEAD 或工作树正在被其他会话修改，停止写入并向用户报告。

不要启动现有的前后端/Electron 开发环境。若之后需要 live/L2 验证，必须使用独立端口、独立 `data_root`、独立 Electron user-data、临时 repo/worktree，并取得用户明确授权。

## 2. 当前已验证的底座

本次 spec-gap 审查前后，工作树保持干净。审查中运行了不启动服务的 scoped 测试：

```bash
PYTHONPATH=. venv/bin/python -m unittest \
  tests.test_agent_goals_skills_trace \
  tests.test_agent_memory_persona \
  tests.test_agent_schedule_tools \
  tests.test_agent_general_p0_contract -v
```

结果：`Ran 15 tests ... OK`。

P0 验证报告还记录过更大的目标测试包：

- `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-p0.md`
- Backend targeted bundle: 112 tests passed.
- Worker/renderer targeted bundle: 85 tests passed.
- Live L2: Not run.

## 3. 已实现但仍偏“底座”的能力

| 领域 | 当前实现 | 主要代码 |
| --- | --- | --- |
| Goal 识别 | 能把“这个页面以后要能自动导出”识别为 onboarding；能识别 workspace 类任务。 | `core/agent/goals.py` |
| Skill registry | 有 `general-agent-skill`、`web-onboarding-skill`、`crawshrimp-adapter-skill`、`web-automation-skill`、`data-analysis-skill`、`scheduled-data-crawl-skill` 的最小注册。 | `core/agent/skills.py` |
| Public trace helper | 有 `public_reasoning_summary`、`toolchain_trace_item` 和脱敏函数。 | `core/agent/public_trace.py` |
| 权限 | 支持 `allow_once`、`allow_session`、`allow_project`、`deny`；拒绝后同 turn/tool/input 不重复开 pending request；`allow_once` 可被消费。 | `core/agent/trust.py`、`core/agent/store.py`、`core/agent/service.py` |
| Workspace | 支持 read/list/grep/apply_patch/write_file/diff，写入会记录 checkpoint/change 摘要。 | `core/agent/workspace.py`、`core/agent/workspace_tools.py` |
| Shell | 支持 foreground/background、timeout、output limit、task_output、kill，重写 HOME/TMP 到 workspace-local。 | `core/agent/shell.py`、`core/agent/shell_tools.py` |
| Memory | 支持 remember/search/forget，带基本脱敏和 keyword scoring；bootstrap 会注入相关记忆。 | `core/agent/memory.py`、`core/agent/service.py` |
| Persona/Soul | 默认人格和灵魂策略会创建并注入 worker bootstrap/system prompt。 | `core/agent/persona.py`、`core/agent/service.py` |
| Schedule/Heartbeat | 提供 `schedules.list/create/run_now/review`、`heartbeat.check` wrapper，复用 `data_sink` / `task_schedules` / `task_runs`。 | `core/agent/schedule_tools.py` |
| Renderer | 已能渲染 permission、shell、diff、explore review、approval。 | `app/src/renderer/components/AgentThread.vue`、`AgentPermissionCard.vue`、`AgentShellCard.vue`、`AgentDiffCard.vue` |

这些能力是有价值的，但还不是 spec 要求的完整“运营智能体平台”。

## 4. Spec 尚未完成的关键缺口

### 4.1 Goal / Plan / OpsReview 还不是正式平台模型

Spec 要的是可持久、可复盘的 `OpsGoal`、`OpsPlan`、`OpsReview`。当前只有很薄的 `classify_goal()`，返回一个 dict；没有正式的 `agent_goals`、`agent_plans`、`agent_ops_reviews` 表，也没有通用自动复盘生成链路。

下一步需要：

1. 新增 `core/agent/planner.py`、`core/agent/review.py`。
2. 在 `AgentStore` 中落 `agent_goals`、`agent_plans`、`agent_ops_reviews`。
3. 每个 turn 至少生成并持久化 goal + plan。
4. 任务结束时按 event/tool_call/output_ref/explore_review 生成 `OpsReview`。

### 4.2 “新后台接入”没有完整串成确定性 agent pipeline

Spec 的首个标杆链路是：

```text
观察页面 -> 搜索知识/现有能力 -> capability match -> explore review
-> 用户选择 one_off / solidify
-> draft adapter -> validate -> install approval
```

当前已有 `browser.observe`、`knowledge.search`、`scripts.search`、`author.*` 和 `AgentExploreReviewCard`，但 goal/skill/capability/public-trace 层没有把它们稳定编排成一条可见、可重放、可测试的产品链路。

下一步需要：

1. 为 onboarding goal 生成固定 plan。
2. 在 FakeRuntimeBridge 下跑通 `observe -> knowledge.search -> scripts.search -> capability_match -> explore_review -> one_off`。
3. 在 FakeRuntimeBridge 下跑通 `observe -> review -> solidify -> draft -> validate -> install approval pending`。
4. 证明 `one_off` 不写 adapter artifact，`solidify` 在非 development zone fail closed。

### 4.3 Capability Graph 仍是局部能力匹配，不是完整图谱

Spec 要统一 `adapter_task / data_tool / browser_tool / author_tool / workspace_tool / ai_tool / knowledge`，并记录 input/output schema、risk、reliability、evidence examples、profile hash。

当前主要是 `scripts.search` 的 capability profile，加上 worker 侧 `app/agent-worker/src/capabilityBroker.mjs` 对 search hits 做评分。还没有后端 `core/agent/capability_graph.py`，也没有 `agent_capabilities` 表。

下一步需要：

1. 新增 `core/agent/capability_graph.py`。
2. 从 `adapters/*/manifest.yaml`、`core/agent/capabilities/script_profiles.py`、knowledge、successful explore/install records 建节点。
3. 把 data/browser/author/workspace/shell 工具也作为 capability node。
4. `scripts.search` / planner / public trace 使用同一 capability graph facade。

### 4.4 对话内公开思路与工具链 trace 没完整落地

Spec 要至少支持：

- `reasoning_summary`
- `toolchain_trace`
- `capability_match_summary`
- `evidence_chain`
- `permission_request`
- `workspace_diff`
- `shell_task`
- `schedule_summary`
- `heartbeat_summary`

当前 public DTO / renderer 主要支持：

- `permission_request`
- `permission_decided`
- `shell_task`
- `workspace_diff`
- `memory_search`
- `memory_updated`
- `schedule_review`
- `heartbeat_status`

Renderer 当前也只渲染 approval、explore review、permission、shell、diff；没有 Goal/Plan/Skill/Capability/PublicTrace/Memory/OpsReview/Schedule/Heartbeat 的完整内联卡片。

下一步需要：

1. 新增 `agent_public_traces` 或等价持久事件。
2. `toolchain_trace` 的 completed/failed 必须由 `agent_tool_calls` 或 Gateway event 投影，不能由模型文本编造。
3. Renderer 增加 inline cards：Goal、Plan、Skill、Capability、Trace、Memory、OpsReview、Schedule、Heartbeat。
4. `AgentWorkbench.vue` 继续保持对话为主；不要做成新的工作台/仪表盘。

### 4.5 Memory 有雏形，但不是完整运营记忆系统

当前 `memory.remember/search/forget` 可用，但还缺：

- `user/platform/adapter/task/page/field/workflow` 等正式 scope。
- `source_goal_id`、`source_review_id`。
- 成功 explore review、adapter alias、字段解释、失败分类的自动写入。
- 低置信记忆只作为提示、不能直接触发副作用的 planner 约束。
- 用户查看、禁用、删除、调整人格偏好的 UI。
- 复盘卡里的“记住这个流程 / 别再这样做 / 下次默认此参数”。

下一步优先把 memory 绑定到 `OpsReview`，否则它会继续像一个 session note 工具，而不是运营记忆。

### 4.6 Persona / Soul 目前更像 prompt 注入，不是强策略层

默认 persona/soul 已经有，但还没有系统性参与 plan/review/permission gating。`evidence_first`、`approval_respect`、`no_fake_success` 应该成为可审计策略，不只是 system prompt 文案。

下一步需要：

1. 新增或扩展 `core/agent/soul_policy.py`。
2. 在 task completion、review 生成、permission decision、public trace 投影处调用 soul policy check。
3. 把 persona notes 写进 `OpsReview`，而不是只存在 prompt 里。

### 4.7 Workspace / Shell 自主权还没达到 Grok Build 式完整度

已接入 shell 和文件工具，但 spec 里的 P1 仍缺：

- rollback 工具和 UX。
- checkpoint 保存可回滚内容，而不只是摘要/hash。
- pre-tool / post-tool / pre-install / post-review hook。
- OS 级 sandbox 或更强隔离。
- `network_policy` 的真实执行约束。
- 后端重启后 background shell 进程恢复/归档能力。

不要倒退成“禁用 shell”。正确方向是继续增强 trust/sandbox/audit/rollback，让它更像 Grok Build 的自主 agent substrate。

### 4.8 定时任务 / 心跳只是 wrapper，还不是完整 P3

当前能 create/list/review/run_now schedule，也能查 heartbeat。但 spec 里的 P3 还缺：

- 用户说“以后每天/每周导出”后的 schedule planner。
- schedule preview 卡片。
- 只允许 stable capability 进入定时的校验。
- capability profile hash / adapter task schema 变化后重新确认。
- `agent_schedule_bindings`、`agent_heartbeat_reviews`。
- skipped / require_login / blocked / orphaned 的 watchdog 复盘。
- 定时任务启停、立即运行、下次运行时间的对话内 UI。
- active run 并发冲突保护的 agent 复盘链路。

注意：P3 必须复用现有 `core/scheduler.py`、`task_schedules`、`task_runs.last_seen_at` 和 `data_sink.heartbeat_run`；不要新造并行 scheduler。

### 4.9 数据分析仍停在工具级，不是组合任务级

已有 `data.list_outputs`、`data.preview_table`、`data.summarize_output`，能支撑 output_ref/Excel 分析的底层动作。但 spec 后续要求的是：

- 导出后自动分析。
- 生成带 evidence 的运营结论。
- 一个 goal 下组合 scripts/data/browser 多步骤。
- blocked 状态恢复。

这属于 P4，不要在没有 Goal/Plan/OpsReview 之前硬写业务 agent。

### 4.10 真实 L2 没跑

`docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-p0.md` 明确写着 Live L2: Not run。

下一位 agent 不得声称已经真实跑通新后台接入、真实浏览器、真实 schedule 或真实 output_ref 分析。若要跑，必须按独立环境和用户授权来。

## 5. 推荐下一步执行顺序

建议不要先扩业务能力，先补平台骨架：

1. **正式化 Goal/Plan/OpsReview/PublicTrace schema**
   - 新增 store 表和 service 方法。
   - create_turn 后持久化 goal。
   - worker bootstrap 带 plan/current goal。
   - terminal 状态生成 ops review。

2. **补 onboarding 端到端 FakeRuntimeBridge 验收**
   - `observe -> knowledge.search -> scripts.search -> capability_match -> explore_review -> one_off`
   - `observe -> review -> solidify -> draft -> validate -> install approval pending`
   - cancel/interrupt/recovery 无 dangling approval/token/artifact/prepared intent。

3. **补 conversation-first inline cards**
   - Goal/Plan/Skill/Capability/PublicTrace/OpsReview。
   - Memory/Schedule/Heartbeat 先能 reduce + render summary。
   - 不要新增常驻工作台面板。

4. **补 CapabilityGraph facade**
   - 先做稳定后端 facade，不急着 FTS/vector。
   - 把现有 `capabilityBroker.mjs` 的评分逻辑逐步迁回 Gateway 权威。

5. **补 P3 schedule/heartbeat 产品闭环**
   - schedule preview + approval。
   - stable capability/profile hash 校验。
   - skipped/stale/require_login/blocked/orphaned review。

6. **最后再做 P4 多能力组合和数据分析自动报告**
   - 等 Goal/Plan/OpsReview 和 evidence_chain 稳定后再做。

## 6. 建议新增/修改的文件地图

优先新增：

```text
core/agent/planner.py
core/agent/review.py
core/agent/capability_graph.py
core/agent/soul_policy.py
core/agent/public_trace.py        # 扩展为持久 trace service
core/agent/schedules.py           # 可选：schedule planner，不替代 schedule_tools
core/agent/heartbeat.py           # 可选：watchdog/review policy
```

优先修改：

```text
core/agent/store.py
core/agent/service.py
core/agent/event_dto.py
core/agent/tool_registry.py
core/agent/tool_harness.py
app/src/agentEventDto.js
app/src/renderer/utils/agentWorkbenchState.js
app/src/renderer/components/AgentThread.vue
app/src/renderer/views/AgentWorkbench.vue
```

优先新增测试：

```text
tests/test_agent_goal_plan_review.py
tests/test_agent_public_trace_projection.py
tests/test_agent_onboarding_pipeline.py
tests/test_agent_capability_graph.py
tests/test_agent_schedule_planner_heartbeat_review.py
app/src/renderer/components/AgentInlineTraceCard.test.js
app/src/renderer/components/AgentInlineOpsReview.test.js
app/src/renderer/components/AgentInlineScheduleCard.test.js
app/src/renderer/components/AgentInlineHeartbeatCard.test.js
```

## 7. 下一位 agent 的验收门槛

最低不要低于这些检查：

```bash
PYTHONPATH=. venv/bin/python -m unittest \
  tests.test_agent_trust \
  tests.test_agent_workspace_tools \
  tests.test_agent_shell_tools \
  tests.test_agent_goals_skills_trace \
  tests.test_agent_memory_persona \
  tests.test_agent_schedule_tools \
  tests.test_agent_tool_harness \
  tests.test_agent_store \
  tests.test_agent_api \
  tests.test_agent_author_tools \
  tests.test_agent_browser_binding \
  tests.test_agent_general_p0_contract \
  tests.test_task_schedules_data_sink \
  tests.test_task_schedules_api \
  tests.test_task_schedules_scheduler -v
```

以及相关 Node 测试：

```bash
node --test \
  app/agent-worker/src/runtimeAdapter.test.mjs \
  app/agent-worker/src/capabilityBroker.test.mjs \
  app/agent-worker/src/intentPlanner.test.mjs \
  app/src/renderer/utils/agentWorkbenchState.test.js \
  app/src/renderer/components/AgentPermissionCard.test.js \
  app/src/renderer/components/AgentShellCard.test.js \
  app/src/renderer/components/AgentDiffCard.test.js \
  app/src/agentEventDto.test.js \
  app/src/renderer/views/AgentWorkbench.permission.test.js \
  app/src/renderer/components/AgentThread.source.test.js
```

如果新增 Goal/Plan/Trace/Review/Schedule/Heartbeat 卡片，必须补对应 reducer/component 测试。

最后跑：

```bash
PYTHONPATH=. venv/bin/python -m py_compile \
  core/agent/workspace.py \
  core/agent/shell.py \
  core/agent/store.py \
  core/agent/service.py \
  core/api_server.py \
  core/agent/event_dto.py \
  core/agent/memory.py \
  core/agent/persona.py \
  core/agent/schedule_tools.py

node --check app/src/main.js
node --check app/src/agentEventDto.js
git diff --check
```

## 8. 给下一位 agent 的直接接手提示

> 继续 `codex/agent-browser-workspace` 上的 Crawshrimp General Agent 平台实现。工作树是 `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`。先核实 `git status --short --branch`、`git rev-parse HEAD`、reflog 和是否有其他进程占用该 worktree。当前 HEAD 是 `a0884de3 feat(agent): extend general agent autonomy substrate`。请先阅读 `docs/superpowers/specs/2026-07-16-crawshrimp-ops-agent-platform-design.md`、`docs/superpowers/plans/2026-07-17-crawshrimp-general-agent-p0.md`、`docs/superpowers/plans/2026-07-17-crawshrimp-general-agent-p1-p3.md`、`docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-p0.md` 和本交接报告。不要把 P1-P3 计划 checkbox 当最终验收。当前已实现 trust/permission/workspace/shell/memory/persona/schedule/heartbeat 的底座，但缺正式 Goal/Plan/OpsReview/PublicTrace、完整 onboarding pipeline、CapabilityGraph、运营记忆闭环、schedule/heartbeat 产品闭环和真实 L2。下一步优先补 schema + FakeRuntimeBridge 端到端 + 对话内结构化卡片。不要启动现有开发环境；如需 L2，必须使用独立端口、独立 data_root、独立 Electron user-data 和用户授权。未经用户要求不要 push、merge 或创建 PR。
