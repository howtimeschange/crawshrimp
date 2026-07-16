# Agent 内嵌浏览器与体验链 Finding 修复计划

> **执行方式：** 在 `codex/agent-browser-workspace` 的既有 linked worktree 中，按 `test-driven-development` 与 `executing-plans` 串行执行。每个生产改动前先写能证明当前缺口的失败回归；不得开启子代理。

**执行分支：** `codex/agent-browser-workspace`

**执行工作树：** `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`

**现场基线：** `a916a8db1f087611d262552c915b39685c79e088`

**目标：** 修复完整 code review 后确认的三条体验链断点：把脚本执行主路径迁移到应用内真实 `WebContentsView`；接通 no-match 后的探查、一次性执行与固化；让 PDF/文档等非表格 `result_files` 也能被同会话、来源可追溯地分析。

## 全局约束

- 保留当前 53 个 tracked 修改、交付型 untracked 文件与 `.electron-user-data-*` 运行证据；不得清理、覆盖或回退用户已有工作。
- 不执行真实业务 L2，不写真实商家数据，不绕过登录、验证码、审批、控制租约或 Adapter 安装审批。
- 不 push、merge、创建 PR 或发布；本计划只在当前会话和本地工作树执行。
- 产品主路径不再启动、探测或依赖固定 `9222` Chrome；旧 managed-Chrome/Screencast 代码可保留为显式兼容路径，但不得成为默认启动或默认 Browser Workspace surface。
- Renderer 永不接收 CDP host/port、WebSocket URL、Target ID、profile 路径、PID、bridge token、原始 CDP 命令或结果文件绝对路径。
- 所有危险动作继续服从 capability binding、参数指纹、审批与 development zone；不得把临时探查产物直接注册进全局 `adapter_loader`。

## 需求—证据矩阵

| Finding / 需求 | RED 证据 | GREEN 证据 | 完成门槛 |
| --- | --- | --- | --- |
| 现有脚本执行必须在抓虾窗口中的真实浏览器里发生 | Node 测试证明默认启动仍调用 9222，Renderer 仍请求 Screencast | `WebContentsView` target、动态 loopback bridge、默认启动顺序与原生 surface 测试 | 默认启动不探测/拉起 9222；脚本 target 与右侧 native view 是同一 target |
| bridge 只能被本机受信任后端使用 | 未带/错 token 的 `/json` 与 WS 当前没有拒绝面 | HTTP/WS token、127.0.0.1 绑定、私有环境变量与 DTO 泄漏测试 | 未授权 HTTP/WS 均拒绝；公开状态与 Renderer payload 不含私密身份 |
| 人工输入与 Agent 自动化不能并发 | native view 当前没有租约拦截 | `before-mouse-event` / `before-input-event` 默认阻断，租约有效时放行；debugger Input 内部标记放行 | 无租约不能操作；过期/释放后立即阻断；自动化 Input 不被误拦截 |
| no-match 必须进入确定性探查 | Broker `no_match` 仅输出文字并结束 | Worker 顺序调用 `chrome.ensure_open → browser.observe → knowledge.search` 并提交持久 review | 搜索 0 候选和“有候选但不匹配”均只创建一个持久 review |
| `one_off` 必须执行经审批的临时方案 | 当前选择后直接终止 | session-scoped 临时草案、validate、独立审批、一次执行、清理与审计事件 | 不进入全局 catalog；未审批不执行；执行后临时能力不可再次发现 |
| `solidify` 必须真正进入 author 流程 | 当前仅返回 `next_tool` | 新 Worker continuation/turn 执行 `author.draft_adapter → validate → install approval` | development zone 外拒绝；安装始终需要新的审批；可追踪终态 |
| 非表格结果可可信分析 | PDF/文档被路由到只支持 rows 的 summarize | 受限文本抽取、页/段来源、大小与类型限制、无内容拒绝 | 同会话 opaque ref 才能读取；无证据不产生行级或文档级结论 |

## 信任边界

```text
Renderer
  仅提交 browser_binding_id + 像素 bounds + 可见性
          │ trusted preload IPC
          ▼
Electron Main
  ├─ 通过 Main token 向 Gateway 解析 Binding → private target
  ├─ 管理 WebContentsView、partition、导航/权限/下载策略
  ├─ 管理 control lease 的本地镜像与 native input gate
  └─ 在 127.0.0.1 动态端口提供 tokenized CDP compatibility bridge
          │ CRAWSHRIMP_EMBEDDED_BROWSER_CDP_URL/TOKEN/PID/PROFILE
          ▼
Python backend / Adapter runtime
  ├─ 校验 embedded runtime identity
  ├─ 继续使用 /json、/json/new、/json/close 与 target WebSocket
  └─ Gateway/SQLite 仍是 run、Binding、审批、事件和 output_ref 权威
```

## Task 1：实现可单测的 WebContentsView CDP compatibility runtime

**文件：**

- 新建：`app/src/embeddedBrowserRuntime.js`
- 新建：`app/src/embeddedBrowserRuntime.test.js`
- 修改：`app/package.json`
- 修改：`app/package-lock.json`

**RED：**

- 未带、错误 token 的 `/json`、`/json/new`、WebSocket upgrade 均失败。
- 正确 token 可以列出、创建、激活和关闭 target；返回的 page WS 只连接对应 target。
- debugger request/response/event 可多路复用，错误保持 CDP error shape。
- target 使用独立持久 partition；导航只允许 `http: / https: / about:blank`，弹窗、权限与下载均走 Main 策略。
- native 鼠标/键盘默认 `preventDefault()`；有效 control lease 放行；过期或释放后恢复阻断；bridge 发出的 `Input.*` 通过内部 in-flight 标记放行。
- view 只能由私有 target id 管理，并对 Renderer bounds 做有限、非负、窗口内裁剪。

运行：

```bash
cd app
node --test src/embeddedBrowserRuntime.test.js
```

**GREEN：**

- 使用 Electron 43 的 `WebContentsView` 和 `webContents.debugger`；每个执行 target 对应一个 view。
- HTTP server 只监听 `127.0.0.1:0`，启动后生成随机 token；`ws` 提升为 direct dependency。
- 提供 `/json/version`、`/json`/`/json/list`、`/json/new`、`/json/activate/{id}`、`/json/close/{id}` 与 browser/page WS。
- 关闭 target、window 或 runtime 时 detach debugger、移除 view、关闭客户端和 server，不留下监听端口。

## Task 2：让 Python backend 识别 tokenized embedded runtime

**文件：**

- 修改：`core/cdp_bridge.py`
- 修改：`core/browser_workspace/models.py`
- 修改：`core/browser_workspace/service.py`
- 修改：`core/api_server.py`
- 修改：`tests/test_cdp_bridge.py`
- 修改：`tests/test_browser_runtime_service.py`

**RED：**

- `CDPBridge` 必须从 `CRAWSHRIMP_EMBEDDED_BROWSER_CDP_URL` 和 token 构造带认证的 HTTP 请求；默认配置不能偷偷回退到 9222。
- embedded identity 只接受 Main 注入的 Electron PID、动态 loopback 端口与精确私有 profile；拒绝 PID/端口/profile/host 任一错配。
- managed-Chrome 的精确 argv/profile/9222 校验继续通过，作为兼容分支。
- `/health` 与 `/settings/chrome-tabs` 使用同一个已配置 bridge。

运行：

```bash
./venv/bin/python -m unittest tests.test_cdp_bridge tests.test_browser_runtime_service -v
```

**GREEN：**

- `ManagedRuntimeIdentity` 增加受限 `runtime_kind`，`embedded_electron` 与 `managed_chrome` 分支分别验证。
- embedded 分支只信任 Main 启动时注入的环境身份，不依赖 Electron 命令行包含 Chrome flags。
- token 只存在于 Main/backend 私有环境与私有 WS URL；公开 DTO、日志和事件继续脱敏。

## Task 3：切换 Main 启动、Renderer surface 与控制租约主路径

**文件：**

- 修改：`app/src/startupServices.js`
- 修改：`app/src/startupServices.test.js`
- 修改：`app/src/main.js`
- 修改：`app/src/preload.js`
- 修改：`app/src/desktopStatus.js`
- 修改：`app/src/desktopStatus.test.js`
- 修改：`app/src/browserInputRelay.js`
- 修改：`app/src/browserInputRelay.test.js`
- 修改：`app/src/renderer/components/BrowserViewport.vue`
- 修改：`app/src/renderer/views/BrowserWorkspace.vue`
- 修改：`app/src/renderer/utils/browserWorkspaceState.js`
- 修改：对应 `*.test.js`、`tests/browser-screencast-ipc.test.js`、`tests/browser-workspace-ui.test.js`

**RED：**

- startup 必须严格 `embedded runtime → backend → runtime registration`，backend env 在 bridge 启动前不可构建。
- 默认 status/launch/check 不再把 9222 作为产品可用性；公开状态只显示 `browserSurface: embedded` 与可用布尔值。
- preload 只暴露 `setEmbeddedBrowserView(bindingId, bounds, visible)`；拒绝 target/URL/token/profile/任意命令字段。
- Main 必须用 Main token 的 `media-bootstrap` 把 binding 解析为 target，并验证 generation 后才能显示 view。
- focus、折叠、切换 binding、窗口销毁、run 终态都会隐藏/释放正确 view；不得串 target。
- native control 请求可在没有 Screencast frame 时用 embedded bounds revision 申请 Gateway lease。

运行：

```bash
cd app
node --test src/startupServices.test.js src/desktopStatus.test.js \
  src/browserInputRelay.test.js src/preloadApiSecurity.test.js
cd ..
node --test tests/browser-screencast-ipc.test.js tests/browser-workspace-ui.test.js
```

**GREEN：**

- `createWindow()` 后启动 embedded runtime，再带私有 env 启动 backend，再注册 runtime。
- `BrowserViewport` 用 native slot + `ResizeObserver` 报告 bounds；不再消费 Screencast canvas/MessagePort 作为默认 surface。
- `BrowserMediaManager`、`ScreencastPump` 与 managed Chrome 保留为显式 legacy compatibility，不参与默认启动。
- quit/restart/backend-recovery 对 bridge/profile/runtime generation 做确定性清理与重新注册。

## Task 4：接通 no-match → 探查 → one-off / solidify

**先决设计：** 在开始生产实现前，新建 `docs/superpowers/plans/2026-07-15-agent-no-match-authoring-closure.md`，冻结临时 Adapter 的 schema、session scope、审批指纹、执行沙箱与清理语义。旧计划“one_off 无副作用结束”由 2026-07-14 新规格“执行经审批临时方案”取代，并在文档中显式记录版本决策。

**预计文件：**

- 修改：`app/agent-worker/src/runtimeAdapter.mjs`
- 修改：`app/agent-worker/src/runtimeAdapter.test.mjs`
- 修改：`core/agent/service.py`
- 修改：`core/agent/store.py`
- 修改：`core/agent/capabilities/chrome.py`
- 修改：`core/agent/capabilities/browser.py`
- 修改：`core/agent/tool_harness.py`
- 修改：`core/api_server.py`
- 修改：`tests/test_agent_author_tools.py`
- 修改：`tests/test_agent_approval_orchestration.py`
- 修改：`app/src/renderer/components/AgentExploreReviewCard.vue` 与测试

**RED/GREEN 核心：**

1. 同时覆盖 `scripts.search.result_count == 0` 与 Broker `fit == no_match`。
2. Worker 确定性执行 `chrome.ensure_open → browser.observe → knowledge.search`，任何一步失败都形成公开、安全、可重试状态。
3. `chrome.ensure_open` 在没有 run/binding 时创建 session-owned exploration Binding；`browser.observe` 只接受该 opaque binding。
4. findings 持久化后才允许用户选择。
5. `one_off` 生成 session-scoped 临时 artifact，走 validate 与独立审批，只执行一次并在终态清理；不得被 `scripts.search` 或全局 loader 发现。
6. `solidify` 创建受审计 continuation，真实执行 author draft/validate/install；development zone 与安装审批继续 fail closed。

## Task 5：扩展非表格 output_ref 的可信读取

**文件：**

- 修改：`core/agent/capabilities/data.py`
- 修改：`core/agent/tool_harness.py`
- 修改：`app/agent-worker/src/runtimeAdapter.mjs`
- 修改：`tests/test_agent_result_files_ux.py`
- 修改：`app/agent-worker/src/runtimeAdapter.test.mjs`

**RED：**

- 同会话 PDF、TXT、Markdown、DOCX 分别产生受限 preview/summarize；跨会话 ref、路径、超限/加密/空文档拒绝。
- PDF/DOCX 输出包含页码或段落来源；不把文档伪装成 table rows。
- 图片与未知二进制明确返回“无可验证文本证据”，Worker 不生成内容结论。

**GREEN：**

- 将 `_read_rows_for_ref` 拆成类型路由：表格/JSON 保持现有契约；文档走只读、大小受限的文本抽取。
- 新增最小 `data.preview_document`（或等价 typed evidence）并让 Worker 按 output kind 选择工具。
- 保留 opaque output_ref 与 session ownership；任何绝对路径只在 trusted backend 内解析。

## Task 6：验证与交接证据

按由小到大的顺序运行，任一步失败都先定位并补回归，不跳过：

```bash
git diff --check

cd app
npm test
npm run agent-worker:build
npm run vite:build
cd ..

./venv/bin/python -m unittest discover -s tests -p 'test*.py' -q
node --test tests/*.test.js
node scripts/agent-script-routing-dry-run.mjs
./venv/bin/python scripts/agent-script-capability-profile-matrix.py
```

最终逐项审计：

1. 默认启动与常规脚本链没有 9222 probe/launch，也没有 Renderer Screencast watch。
2. 右侧 native view 与 Adapter 使用同一 Binding target；切换/折叠/终态不串 view。
3. Renderer/事件/status/日志不含 token、target、WS、PID、profile 或绝对输出路径。
4. no-match 两种入口都形成持久 review；one-off 与 solidify 均有真实终态和审计事件。
5. 表格、JSON、PDF、文档分析均先读取同会话证据；无证据时明确拒绝推断。
6. 明确记录“未执行真实业务 L2”，不得将 fake/runtime 单测表述为真实站点验收。

## 完成定义

- 上述 Task 1–5 的新增 RED 均被对应实现转绿，focused 与全量门禁通过。
- 产品默认体验形成两条真实闭环：`scripts.* → embedded target → result_files → analysis`；`no_match → explore → approved one_off | author solidify`。
- 兼容代码存在不等于产品主路径仍依赖它；默认启动和 Renderer 结构证据必须证明 9222/Screencast 已退出主路径。
- 所有已知安全边界保持或收紧，且没有执行真实业务 L2、没有发布或远端写操作。
