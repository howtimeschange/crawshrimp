# Agent Browser UX / Script-First 接手报告

**日期**: 2026-07-14（已更新：剩余改动已 commit）  
**分支**: `codex/agent-browser-workspace`  
**工作树**: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`  
**工作区状态**: **干净**（`git status` 无未提交改动；本地 data 已 gitignore）  
**未 push**

## Git tip（本会话两次本地 commit）

```
afb91197 feat(agent): script-first worker auto-chain, result files, and full-catalog matrix
ee6b97b8 fix(agent): Chinese step labels, reliable in-app browser preview, responsive chat
7d4cf4e7 fix(agent): chrome ensure open, tool events, hide chat completion banner
```

| Commit | 范围 | 概要 |
|--------|------|------|
| **`ee6b97b8`** | 10 files, +908/−77 | 中文步骤标题、内置预览绑定/screencast、聊天响应式 |
| **`afb91197`** | 29 files, +3976/−380 | Worker 自动链、结果文件、catalog 矩阵、harness、验证文档、gitignore 本地 data |

**勿提交目录**（已写入 `.gitignore`）:
- `.crawshrimp-dev-agent-browser/`
- `.electron-user-data-agent-browser/`

---

## 1. 产品目标（三套 UX 流）

1. **命令 → 已有脚本**：search → inspect → 审批确认 → `scripts_run` 注入；**应用内只读浏览器预览（screencast）**，结果文件作为聊天附件。
2. **无脚本 → 探查/编写**：skills + NL 评审 → 一次性 vs 固化 adapter。
3. **分析脚本产出**：聊天内 data 工具链。

设计原则：**Gateway 权威**；Pi Worker 工具在 context 上；C1/C2/C3；managed Chrome CDP + Screencast Scheme A；审批 auto/ask/manual。

Fixture 锚点 UI（`?browserWorkspaceFixture=anchor`）有中文步骤与假浏览器画面；真实路径已补中文步骤 + 绑定下发 + 布局 reflow。

---

## 2. Commit A — `ee6b97b8`（UI / 预览 / 步骤中文）

### 2.1 中文步骤标题
- 文件: `app/src/renderer/utils/agentWorkbenchState.js`
- `humanizeToolStepLabel()` + `TOOL_STEP_LABELS`
- `scripts_search` → **查找可复用脚本**
- `scripts_inspect` → **检查任务参数**
- `scripts_run` → **执行脚本**
- 另有 chrome/browser/data/knowledge/author 映射；`code` 仍保留英文工具名
- 单测: `agentWorkbenchState.test.js`

### 2.2 内置浏览器预览可靠性
| 问题 | 修复 |
|------|------|
| 展开面板无 binding →「暂无浏览器任务」 | `prepare_run` 后 `_emit_browser_workspace_request(..., browser_binding_id=...)`（`core/agent/service.py`） |
| 前端只从 approval 取 binding | `browser_workspace_request` 也写入 `session.browser_binding_id` |
| terminal/error 立刻清空 binding | **不再**因 failed/completed/error 清空；仅 `browser_binding_status released/invalid` 清空 |
| 首帧丢失 / 卡「正在连接」 | MessagePort **不再 transfer** ArrayBuffer；8s 无首帧超时；泵错误 post `type:error` |
| 独立 Chrome 窗口 | **设计如此**（managed headed + CDP）；应用内只读 screencast；登录须点「在真实 Chrome 中打开」 |

相关: `browserMediaManager.js`, `BrowserWorkspace.vue`, `agentWorkbenchState.js`, `service.py`

### 2.3 聊天区响应式
- 分栏: `minmax(0, left%) + 7px + minmax(0, 1fr)`（去掉 420/560 硬下限）
- Agent 栏 `min-width:0`、`overflow-wrap`、container queries 720/620/420
- 文件: `BrowserWorkspace.vue`, `AgentWorkbench.vue`, `AgentThread.vue`, `AgentApprovalCard.vue`

### 2.4 相关单测
```bash
node --test \
  app/src/renderer/utils/agentWorkbenchState.test.js \
  app/src/browserMediaManager.test.js \
  tests/browser-workspace-ui.test.js
```

---

## 3. Commit B — `afb91197`（剩余 script-first 栈，已全部入库）

此前工作区未提交的核心能力，**已全部整理进本 commit**。

### 3.1 Worker / Desktop
| 路径 | 内容 |
|------|------|
| `app/agent-worker/src/runtimeAdapter.mjs` (+tests) | empty_completion、search 摘要、**executeIntent 自动链** inspect→run、参数解析、唯一 event id |
| `app/agent-worker/src/index.mjs` | toolChoice 等 |
| `app/src/agentEventDto.js` | 工具事件摘要 allowlist |
| `app/src/agentWorkerSupervisor.js` | empty_completion → failed |
| `app/src/main.js` / `preload.js` | IPC/agent 相关补充 |

### 3.2 Gateway / Core
| 路径 | 内容 |
|------|------|
| `core/agent/tool_harness.py` | script-first 中文提示与 skills |
| `core/agent/tool_registry.py` | C3 等注册调整 |
| `core/agent/event_dto.py` | 公开 payload 字段扩展 |
| `core/agent/capabilities/scripts.py` | search top-N |
| `core/agent/capabilities/data.py` | collect_run_outputs / 结果文件 |
| `core/api_server.py` | development_zone 等 |
| `core/agent/catalog_matrix.py` | L0/L1 全目录矩阵 |

### 3.3 测试
| 路径 | 内容 |
|------|------|
| `tests/test_agent_full_catalog_matrix.py` | 全目录矩阵（历史约 66/66） |
| `tests/test_agent_result_files_ux.py` | 结果附件 UX |
| `tests/test_agent_search_truncation.py` | search 截断 |
| `tests/test_agent_{author_tools,script_catalog,tool_harness}.py` | 既有测试更新 |

### 3.4 文档 / 验证
| 路径 | 内容 |
|------|------|
| `docs/superpowers/verification/2026-07-14-agent-browser-ux-handoff.md` | 本接手报告 |
| `docs/superpowers/verification/2026-07-14-agent-three-ux-flows.md` | 三套 UX 流 |
| `docs/superpowers/verification/2026-07-14-agent-full-catalog-experiment.md` | 矩阵实验说明 |
| `docs/superpowers/verification/2026-07-14-agent-full-catalog-matrix.json` | 矩阵结果 JSON |
| `docs/superpowers/plans/2026-07-14-agent-script-first-roadmap.md` | 路线图微调 |
| `.superpowers/sdd/task-{1,3,4}-report.md` | SDD 任务报告 |

### 3.5 建议回归命令
```bash
cd /Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace

# JS（UI + media + workbench）
node --test \
  app/src/renderer/utils/agentWorkbenchState.test.js \
  app/src/browserMediaManager.test.js \
  tests/browser-workspace-ui.test.js \
  app/agent-worker/src/runtimeAdapter.test.mjs

# Python（矩阵 / 结果 / harness）
./venv/bin/python -m pytest \
  tests/test_agent_full_catalog_matrix.py \
  tests/test_agent_result_files_ux.py \
  tests/test_agent_search_truncation.py \
  tests/test_agent_tool_harness.py \
  tests/test_agent_script_catalog.py \
  -q
```

---

## 4. 运行时 / 如何启动

### 路径与环境
```bash
export CRAWSHRIMP_DATA=/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace/.crawshrimp-dev-agent-browser
export CRAWSHRIMP_ALLOW_DATA_FALLBACK=1
export CRAWSHRIMP_APP_ENV=development
export CRAWSHRIMP_AGENT_DEVELOPMENT_ZONE=1
```

### 典型 dev
- Vite: `app/` 下 `vite --host 127.0.0.1 --port 5173`
- Electron:
```bash
cd .../app
node ./node_modules/.bin/electron \
  --remote-debugging-port=9223 \
  --user-data-dir=.../.electron-user-data-agent-browser .
```
- Backend: Electron 子进程 `python -m core.api_server`；端口可能漂移（曾用 **18767**）
- Managed Chrome CDP: **9222**（headed 独立窗口 + 应用内 screencast）

### 日志
- `.crawshrimp-dev-agent-browser/logs/desktop.log`
- `/tmp/crawshrimp-agent-browser-electron-restart.log`（若用过重启脚本）

### 重启注意
- 改 `main.js` / `browserMediaManager.js` / Python backend / **worker** → **重启 Electron**
- 仅改 renderer Vue（Vite）→ 热更新或刷新
- 旧 backend 占端口时会自动换端口；确认 UI「核心」为绿

---

## 5. 已知阻塞 / 产品缺口

### 5.1 Temu 导出仍失败（业务）
- 日志: `页面未加载或未登录，请先打开 Temu 商品数据页面`
- 用户需在 **真实 Chrome** 登录 managed profile 后重试
- 失败后 backend 可能 **release binding**；前端虽保留 binding id，media-bootstrap 可能 4xx → 应显示错误+重试

### 5.2 预览 vs 独立 Chrome（预期）
- 预览 = **只读** screencast，不能在预览里打字登录
- 登录: 「在真实 Chrome 中打开」
- 「还是弹独立 Chrome」在登录场景是预期；预览黑屏/无绑定才是 bug

### 5.3 UX 仍可产品化
- 步骤中文已做；审批/消息流仍可能混 tool 术语
- 失败时步骤可能仍显示橙色 running，而 turn 已 failed

### 5.4 登录失败后 binding 生命周期（P1）
- 可延迟 release，或明确 emit `browser_binding_status`，便于预览继续看登录页

---

## 6. 关键架构速查

```
Renderer AgentWorkbench
  → extractBrowserBindings(session.browser_binding_id)
  → App browserWorkspaceBindings
  → BrowserWorkspace.syncWatch → cs.startBrowserWatch(bindingId)
Main BrowserMediaManager
  → POST /browser/bindings/{id}/media-bootstrap
  → ScreencastPump → MessagePort frames → canvas
Gateway AgentService._run_script_with_prepared_approval
  → prepare_run → emit browser_workspace_request(+binding)
  → approval_required → wait → dispatch → wait_run_terminal
  → result_files / error
Worker runtimeAdapter
  → empty_completion 失败；executeIntent 自动 search→inspect→run
```

**事件 → UI binding**
- `browser_workspace_request` + `browser_binding_id`
- `approval_required` + `browser_binding_id`
- terminal **不再**清空；清空: binding released/invalid

**步骤 label**: `appendStep` → `humanizeToolStepLabel(name)`

---

## 7. 建议下一任优先级

### P0
1. **重启 Electron** 加载 `afb91197` 全量（尤其 worker + gateway）
2. **真机回归**：新建会话 → 「导出 Temu 近7天商品数据」
   - 步骤是否中文
   - 是否自动 search→inspect→run / 审批
   - prepare 后右侧是否出预览
   - 拖宽预览聊天是否 reflow
3. 跑 §3.5 单测套件

### P1
4. Temu 登录成功后验证 **结果附件** 与 data 分析流
5. 登录失败时 binding 生命周期 / 步骤状态与 turn 一致
6. Chrome 启动体验（是否抢焦点）— 产品决策

### P2
7. Push 分支 / 开 PR（当前仅本地 commit）
8. 全目录矩阵 CI 化

---

## 8. 有用命令

```bash
cd /Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace

git log -3 --oneline
git status -sb   # 应为空

curl -s http://127.0.0.1:9222/json/list | head
sqlite3 .crawshrimp-dev-agent-browser/agent-runtime.db \
  "select sequence,event_type,substr(payload_json,1,120) from agent_events order by rowid desc limit 20"
```

---

## 9. 用户原话关注点（会话）

1. 工作流 UI 像 mock、真实路径只有 NL + 原始工具  
2. 不自动执行 / 卡在搜索 → **worker 自动链在 `afb91197`**  
3. 浏览器预览不出来，仍操作独立 Chrome → **绑定/screencast 在 `ee6b97b8`**；登录仍须真实 Chrome  
4. 预览扩大后聊天被截断 → **`ee6b97b8` 响应式**  
5. scripts_search/inspect/run 要中文 → **`ee6b97b8`**  
6. 未提交改动整理 commit → **`afb91197`，工作区已干净**

---

## 10. 一句话交接

> 分支 `codex/agent-browser-workspace` 本地 tip **`afb91197`**（叠在 **`ee6b97b8`** 上）：UI 预览/响应式/中文步骤 + script-first worker 自动链/结果文件/catalog 矩阵均已 **commit 且工作区干净**。下一任重启 Electron 后真机回归 Temu 登录与 screencast，再考虑 push/PR。
