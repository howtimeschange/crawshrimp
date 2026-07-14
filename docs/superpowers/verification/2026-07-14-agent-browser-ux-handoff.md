# Agent Browser UX / Script-First 接手报告

**日期**: 2026-07-14  
**分支**: `codex/agent-browser-workspace`  
**工作树**: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`  
**最新本地 commit（本轮已提交）**: `ee6b97b8`  
**HEAD 前序**: `7d4cf4e7` → `4224ae03` → `556accfd`

---

## 1. 产品目标（三套 UX 流）

1. **命令 → 已有脚本**：search → inspect → 审批确认 → `scripts_run` 注入；**应用内只读浏览器预览（screencast）**，结果文件作为聊天附件。
2. **无脚本 → 探查/编写**：skills + NL 评审 → 一次性 vs 固化 adapter。
3. **分析脚本产出**：聊天内 data 工具链。

设计原则：**Gateway 权威**；Pi Worker 工具在 context 上；C1/C2/C3；managed Chrome CDP + Screencast Scheme A；审批 auto/ask/manual。

Fixture 锚点 UI（`?browserWorkspaceFixture=anchor`）已有中文步骤与假浏览器画面；**真实路径**此前是原始工具名 + 绑定易丢 + 布局裁切。

---

## 2. 本轮已提交（`ee6b97b8`）

### 2.1 中文步骤标题
- 文件: `app/src/renderer/utils/agentWorkbenchState.js`
- `humanizeToolStepLabel()` + `TOOL_STEP_LABELS`
- `scripts_search` → **查找可复用脚本**
- `scripts_inspect` → **检查任务参数**
- `scripts_run` → **执行脚本**
- 另有 chrome/browser/data/knowledge/author 映射；`code` 仍保留英文工具名
- 单测: `agentWorkbenchState.test.js`（humanize + tool_call 步骤）

### 2.2 内置浏览器预览可靠性
| 问题 | 修复 |
|------|------|
| 展开面板无 binding →「暂无浏览器任务」 | `prepare_run` 后 `_emit_browser_workspace_request(..., browser_binding_id=...)`（`core/agent/service.py`） |
| 前端只从 approval 取 binding | `browser_workspace_request` 也写入 `session.browser_binding_id` |
| terminal/error 立刻清空 binding | **不再**因 failed/completed/error 清空；仅 `browser_binding_status released/invalid` 清空 |
| 首帧丢失 / 卡「正在连接」 | MessagePort **不再 transfer** ArrayBuffer（structured clone）；8s 无首帧超时；泵错误 post `type:error` |
| 独立 Chrome 窗口 | **设计如此**（managed headed Chrome + CDP）；应用内是只读 screencast；登录须点「在真实 Chrome 中打开」 |

相关: `browserMediaManager.js`, `BrowserWorkspace.vue`, `agentWorkbenchState.js`, `service.py`

### 2.3 聊天区响应式（浏览器面板扩大）
- 分栏由 `minmax(420px)+minmax(560px)` 改为 `minmax(0, left%) + minmax(0, 1fr)`
- Agent 栏 `min-width:0`、`overflow-wrap`、container queries 720/620/420
- 文件: `BrowserWorkspace.vue`, `AgentWorkbench.vue`, `AgentThread.vue`, `AgentApprovalCard.vue`

### 2.4 测试（本轮相关）
```bash
cd /Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace
node --test \
  app/src/renderer/utils/agentWorkbenchState.test.js \
  app/src/browserMediaManager.test.js \
  tests/browser-workspace-ui.test.js
# 预期: 全部 pass
```

---

## 3. 仍未提交的工作区改动（重要！）

`ee6b97b8` **只提交了 10 个 UX 相关文件**。下列仍是 **modified / untracked**，下一任必须接手或分 commit：

### 3.1 Modified（核心功能，勿丢）
| 路径 | 内容概要（据会话历史） |
|------|------------------------|
| `app/agent-worker/src/runtimeAdapter.mjs` (+tests) | empty_completion、search 摘要、executeIntent 自动链 inspect→run、参数解析、唯一 event id |
| `app/agent-worker/src/index.mjs` | toolChoice 等 |
| `app/src/agentEventDto.js` | 工具事件摘要 allowlist |
| `app/src/agentWorkerSupervisor.js` | empty_completion → failed |
| `app/src/main.js` / `preload.js` | 少量 IPC/agent 相关 |
| `core/agent/tool_harness.py` | 中文/script-first 提示与 skills |
| `core/agent/tool_registry.py` | C3 等 |
| `core/agent/event_dto.py` | 公开 payload 字段 |
| `core/agent/capabilities/scripts.py` | search top-N |
| `core/agent/capabilities/data.py` | collect_run_outputs / 结果文件 |
| `core/api_server.py` | development_zone 等 |
| `tests/test_agent_*.py` | harness/catalog/author 单测更新 |
| `docs/.../agent-script-first-roadmap.md` | 路线图微调 |
| `.superpowers/sdd/task-*-report.md` | SDD 报告（可低优先级） |

### 3.2 Untracked（建议纳入下一 commit）
| 路径 | 内容 |
|------|------|
| `core/agent/catalog_matrix.py` | L0/L1 全目录矩阵 |
| `tests/test_agent_full_catalog_matrix.py` | 66/66 矩阵实验 |
| `tests/test_agent_result_files_ux.py` | 结果附件 UX |
| `tests/test_agent_search_truncation.py` | search 截断 |
| `docs/superpowers/verification/2026-07-14-agent-*.md/json` | 验证文档 |

### 3.3 切勿提交
- `.crawshrimp-dev-agent-browser/` — 本地 data/chrome profile/logs
- `.electron-user-data-agent-browser/` — Electron userData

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
- Vite: `app/` 下 `vite --host 127.0.0.1 --port 5173`（可能已在跑）
- Electron:
```bash
cd .../app
node ./node_modules/.bin/electron \
  --remote-debugging-port=9223 \
  --user-data-dir=.../.electron-user-data-agent-browser .
```
- Backend: Electron 子进程启动 `python -m core.api_server`；端口可能漂移（最近成功过 **18767**，健康检查 200）
- Managed Chrome CDP: **9222**（headed 独立窗口 + 应用内 screencast）

### 日志
- Electron/API: `.crawshrimp-dev-agent-browser/logs/desktop.log`
- 重启日志: `/tmp/crawshrimp-agent-browser-electron-restart.log`

### 重启注意
- 改 `main.js` / `browserMediaManager.js` / Python backend → **必须重启 Electron**
- 仅改 renderer Vue（经 Vite）→ 热更新或刷新即可
- 重启时若旧 backend 占端口，会自动换端口；确认 UI 状态点「核心」为绿

---

## 5. 已知阻塞 / 产品缺口

### 5.1 Temu 导出仍失败（业务）
- 日志: `页面未加载或未登录，请先打开 Temu 商品数据页面`
- 路径: managed Chrome 打开 `agentseller.temu.com/newon/goods-data`，用户需在 **真实 Chrome** 登录后重试
- 失败后 binding 可能被 **backend release**；前端虽保留 binding id，media-bootstrap 可能 4xx → 预览应显示错误+重试，而不是「暂无」

### 5.2 预览 vs 独立 Chrome（预期）
- 预览 = **只读** screencast，不能在预览里打字登录
- 登录: 「在真实 Chrome 中打开」
- 用户体感「还是弹独立 Chrome」在登录场景是预期；若预览黑屏/无绑定才是 bug

### 5.3 真实路径 UX 仍偏「工程」
- 步骤中文已做；审批卡片/消息流仍可能混 tool 术语
- Fixture 工作流文案（「等待执行确认」等）与真实事件映射未完全产品化

### 5.4 未提交代码与已提交 UI 的一致性
- Worker auto-continue / empty_completion 等在 **未提交** `runtimeAdapter.mjs`
- 若只拉 `ee6b97b8` 而不带工作区修改，自动 inspect→run 可能不完整

---

## 6. 关键架构速查

```
Renderer AgentWorkbench
  → extractBrowserBindings(session.browser_binding_id)
  → App browserWorkspaceBindings
  → BrowserWorkspace.syncWatch → cs.startBrowserWatch(bindingId)
Main BrowserMediaManager
  → POST /browser/bindings/{id}/media-bootstrap (main token)
  → ScreencastPump → MessagePort frames → canvas
Gateway AgentService._run_script_with_prepared_approval
  → prepare_run → emit browser_workspace_request(+binding)
  → approval_required → wait → dispatch → wait_run_terminal
  → result_files / error
```

**事件 → UI binding**
- `browser_workspace_request` + `browser_binding_id`（本轮）
- `approval_required` + `browser_binding_id`
- `run_status`/`turn_status` 可带 binding，**terminal 不再清**
- 清空: `browser_binding_status` released/invalid

**步骤 label**
- `appendStep` → `humanizeToolStepLabel(name)`

---

## 7. 建议下一任优先级

### P0（立刻）
1. **提交或 stash 整理未提交核心代码**（worker + tool_harness + data 结果附件 + catalog 矩阵），避免只带 UI commit 丢后端能力  
2. **真机回归**：新建会话 → 「导出 Temu 近7天商品数据」  
   - 步骤是否中文  
   - prepare 后右侧是否出现绑定 + 画面（非「暂无浏览器任务」）  
   - 拖宽预览聊天是否 reflow  
3. **Temu 登录**：真实 Chrome 登录后重跑，验证附件与失败文案

### P1
4. 登录失败时 **延迟 release binding** 或 emit `browser_binding_status`，让预览可继续看登录页  
5. 审批/运行中步骤状态与 `scripts_run` 失败时 UI 一致（避免「橙色 running」但 turn 已 failed）  
6. Chrome 启动体验（最小化 / 不抢焦点）— 产品决策

### P2
7. 全目录矩阵 PR 化（`catalog_matrix` + tests + verification json）  
8. 清理 SDD task reports 是否入库  

---

## 8. 有用命令

```bash
# 工作树
cd /Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace

# 未提交概览
git status -sb
git diff --stat HEAD

# 本轮相关单测
node --test app/src/renderer/utils/agentWorkbenchState.test.js \
  app/src/browserMediaManager.test.js tests/browser-workspace-ui.test.js

# Python 矩阵（若已装依赖；依赖未提交文件）
./venv/bin/python -m pytest tests/test_agent_full_catalog_matrix.py -q

# CDP 是否活着
curl -s http://127.0.0.1:9222/json/list | head

# 最近 agent 事件（登录失败排查）
sqlite3 .crawshrimp-dev-agent-browser/agent-runtime.db \
  "select sequence,event_type,substr(payload_json,1,120) from agent_events order by rowid desc limit 20"
```

---

## 9. 会话中用户原话关注点

1. 工作流 UI 像 mock、真实路径只有 NL + 原始工具  
2. 不自动执行 / 卡在搜索（worker auto-chain 在未提交 runtimeAdapter）  
3. **浏览器预览不出来，仍操作独立 Chrome**  
4. **预览扩大后聊天文案被截断**  
5. **scripts_search/inspect/run 要中文** ← 已做并 commit  

---

## 10. 一句话交接

> 分支 `codex/agent-browser-workspace`：UI 预览/响应式/中文步骤已在 `ee6b97b8`；**大量 script-first 后端与 worker 自动链仍在工作区未提交**。下一任先保全未提交 diff，再真机验证 Temu 登录 + 内置 screencast，然后把 worker/data/catalog 拆 commit 收口。
