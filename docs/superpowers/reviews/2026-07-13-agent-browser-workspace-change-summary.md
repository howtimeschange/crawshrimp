# Agent Browser Workspace 分支改动总结与审查交接

## 1. 当前快照

- 工作区：`/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
- 分支：`codex/agent-browser-workspace`
- 本轮 Inline closure 修改前 HEAD：`474310680254fab1829f3fc380090d781cde11d5`；本总结、启动恢复修复与测试会形成新的最终提交，reviewer 必须现场执行 `git rev-parse HEAD`，不能把这里的 pre-commit 快照当成最终 HEAD。
- 已合入的最新 `origin/main`：`95d549527891c377f1d82444c1f22d8736021baa`
- main 合并提交：`4bb4d507da0347af893ff9a6c09eae0424b0bba7`
- 本轮修改前审查范围：`origin/main..47431068`，152 commits、202 files、`+52,599/-662`；最终审查范围必须从现场 `BASE=$(git merge-base origin/main HEAD)` 到现场 `HEAD` 重新计算。
- 完整 diff 包：在最终总结提交后，从实际 `BASE=$(git merge-base origin/main HEAD)` 到实际 `HEAD` 重新生成；不得使用旧的 `b6f1b8ab` 包。
- 当前状态：未 push、未创建 PR、未回合 main。2026-07-13 再次 `git fetch origin main --prune` 后 `origin/main` 仍为 `95d54952` 且已是分支祖先，因此同步仍为 no-op，没有制造空 merge commit。
- 执行方式：用户已明确暂停 subagent/Grok，最终 closure 改为 Codex 主代理 Inline Execution。本轮没有运行最终 Codex/Grok 双审；下方 review prompt 就是留给下一位独立 agent 的 clean-room 审查入口，不能把更早的 reviewer 结论冒充对最终提交的审查。

两个目录是隔离运行数据，不属于代码，任何 reviewer 或修复 agent 都不得 stage、删除或 `git clean`：

- `.crawshrimp-dev-agent-browser/`
- `.electron-user-data-agent-browser/`

## 2. 这次交付解决了什么

本分支把原先分散在脚本、适配器、Chrome CDP 和 Electron 页面中的能力，组合成一个受 Gateway 控制的「智能体 + Browser Workspace」产品面：模型负责规划和工具循环，Gateway 负责状态、权限、审批、审计和真实副作用，Electron Main 负责敏感 IPC 与浏览器媒体通道，Renderer 只拿安全的公开 DTO。

```text
Renderer Agent UI
    | cloneable public DTO / safe IPC
Electron Main
    | Agent API + main-only media bootstrap
Python Gateway
    | session / turn / event / approval / binding authority
Pi Worker ---- short-lived turn token + selected provider only
    |
Guarded capabilities ---- scripts / browser / chrome / data / authoring
    |
Managed Chrome 9222 ---- owner-scoped CDP target + Screencast
```

主要产品结果：

- 新增智能体会话、消息流、审批卡片、模式与供应商/模型选择。
- 新增最多两个并行任务的 BrowserBinding，并把每个 Run 强绑定到自己的 CDP target 与 generation。
- 新增只读 CDP Screencast 工作台、任务切换、收起/展开和精确目标真窗口接管。
- 新增安全附件：PNG/JPEG/WebP/PDF/TXT/MD/CSV/XLSX、预览、限制、发送后清空。
- 修复用户看到的 provider credential Fake-IP 报错与 Electron `An object could not be cloned.`。
- 把模型供应商选择移到输入框 footer，并在收起/窄窗口下保持底部居中的 Codex 式 composer rail。
- 增加 Worker、ASAR、secret、forbidden-tool、license、签名与更新 drain 门槛。
- Adapter 安装现在必须经过服务端 hash 绑定的人类 `allow_once` 审批；取消、打断、拒绝、过期和重复调用均 fail-closed。

## 3. 问题、根因、修复与代码落点

### 3.1 Agent Runtime 没有统一权威状态

**问题**：原有任务/脚本能力没有统一的 session、turn、event、checkpoint、approval 和 recovery 模型，模型循环容易和真实副作用各自维护状态。

**解决**：新增 SQLite 事务存储和 `AgentService` 门面；Gateway 成为会话、事件序列、审批、prepared intent、终态和恢复的唯一权威。Worker 只执行模型/工具循环，不直接持久化业务状态。

**改动点**：

- `core/agent/store.py`：SQLite schema、事务、幂等事件、turn/token/approval/prepared intent/attachment 持久化。
- `core/agent/service.py`：turn orchestration、审批状态机、恢复、终态清理、Worker bootstrap。
- `core/agent/models.py`、`core/agent/approvals.py`、`core/api_server.py`：模型与 HTTP API。
- `tests/test_agent_store.py`、`tests/test_agent_api.py`、`tests/test_agent_approval_orchestration.py`。

### 3.2 保存模型 Key 报 `internet provider resolved to forbidden address: 198.18.1.10`

**问题**：macOS 本机透明代理/Fake-IP 环境会把 provider 域名解析到 `198.18.0.0/15`。旧路径先按目标 DNS 做 SSRF 拒绝，导致合法 provider 的保存、测试和模型刷新失败。

**根因**：目标直连与显式本机 HTTP 代理没有区分；Worker 的真实 fetch 路径也没有统一复用 Gateway 选定的受控网络 route。

**解决**：

- 如果系统提供合法的 loopback HTTP proxy，Gateway 先验证代理本身并返回 `proxy` route，不再用本机 Fake-IP 结果误判目标直连。
- 直连仍执行 scheme、origin、DNS、私网/回环/保留地址、redirect 和 credential-origin 防护。
- Python provider 客户端使用 HTTP CONNECT 后在 tunnel 内对 provider 做 TLS。
- Worker 使用受验证的 direct/proxy route；Gateway API fetch 始终使用 unrouted backing fetch，避免被 provider origin guard 误拦。
- 使用 `AsyncLocalStorage` 隔离重叠 turn 的 provider fetch route，避免并发串 provider。

**改动点**：

- `core/agent/provider_network.py`、`core/agent/providers.py`。
- `app/agent-worker/src/providerFetch.mjs`、`gatewayClient.mjs`、`providerRegistry.mjs`、`index.mjs`。
- `app/src/main.js`：把可用的系统 proxy 环境安全传给后端。
- `tests/test_agent_provider_network.py`、`tests/test_agent_providers.py`、`app/agent-worker/src/providerFetch.test.mjs`。

### 3.3 发送消息报 `An object could not be cloned.`

**问题**：Electron IPC 曾把后端原始对象、运行时私有字段或不可 structured-clone 的值直接返回 Renderer，消息发送/状态读取会在 IPC 边界失败；同一问题还可能泄漏 token、target/generation 或 CDP 信息。

**解决**：所有 public status、launch result、workbench event、approval、binding 和 attachment 响应都通过显式 allowlist 转换为普通 JSON DTO；后端事件继续作为权威来源，Renderer 不保存或回写私有运行时对象。

后续真实 Electron 回归又发现同一安全改造把生产 Worker 的 `message_id`/`delta` 一并裁掉。最终 DTO 仅补回 clone-safe 的 `message_id`、`delta`、`content`，继续递归拒绝 token/credential/path/CDP/target/generation；成功创建 turn 后，Renderer 以 `user-<turn_id>` 幂等投影一条本地 user 消息。

**改动点**：

- `app/src/desktopStatus.js`、`app/src/main.js`、`app/src/preload.js`。
- `app/src/renderer/utils/agentWorkbenchState.js`、`browserWorkspaceState.js`。
- `core/agent/service.py`、`core/api_server.py` 的公开 DTO 路径。
- `tests/agent-browser-security.test.js`、`tests/agent-workbench-navigation.test.js`、App IPC/状态 reducer 测试。
- `core/agent/event_dto.py`、`app/src/agentEventDto.js` 与对应 Python/Main/reducer joined regressions。

### 3.4 Provider 凭证和配置边界不完整

**问题**：API key 可能通过 bootstrap、日志、错误或错误 origin 被暴露；custom provider 更新可能覆盖已有兼容配置；真实 worker provider 流量与 Gateway 校验路线可能不一致。

**解决**：

- AES-GCM 本地凭证存储，origin 作为 AAD；拒绝不安全 master key 和 symlink key 文件。
- public provider DTO 只返回 mask/status，不返回 key。
- Worker 每个 turn 只得到当前 provider 的短期内存凭证与受控 route。
- custom provider 更新合并保留 compat；保存、刷新、测试统一重新验证 origin/network。
- provider 与 Gateway fetch 路由分离，并对错误/诊断做 key redaction。

**改动点**：

- `core/agent/credential_store.py`、`provider_network.py`、`providers.py`。
- `app/agent-worker/src/runtimeAdapter.mjs`、`providerFetch.mjs`、`gatewayClient.mjs`。
- `app/src/renderer/views/SettingsPage.vue`、`app/src/main.js`。
- `tests/test_agent_credentials.py`、`tests/test_agent_providers.py`、Worker provider tests。

### 3.5 模型不应获得通用 shell/文件权限

**问题**：把完整 coding-agent 工具面交给模型会绕过抓虾已有的 adapters/scripts 权限边界。

**解决**：新增 capability registry 与双轴 policy，只开放受约束的 `scripts.search/inspect/claim/run`、browser observe、chrome、data 和隔离 adapter authoring；禁止 `pi-coding-agent`、shell、bash、通用 read/write/file tools。

**改动点**：

- `core/agent/tool_registry.py`、`policy.py`。
- `core/agent/capabilities/scripts.py`、`browser.py`、`chrome.py`、`data.py`、`knowledge.py`、`author.py`。
- `app/scripts/agent-build-gates.js` 的 forbidden-tool/secret/dependency gates。
- `tests/test_agent_c1_tools.py`、`tests/test_agent_author_tools.py`、`tests/test_agent_policy.py`。

### 3.6 审批、prepared intent 与真实副作用可能脱节

**问题**：allow-once/allow-session、拒绝、过期、Abort、Worker 崩溃、Gateway 重启与重复消费之间曾存在竞态；截图证据和执行目标可能不是同一 browser generation。

**解决**：审批票据绑定 nonce、参数 hash、session/turn、BrowserBinding、runtime generation、target generation 和 evidence；prepared intent 使用事务状态机、单次 claim、幂等终态和恢复；L2 在审批前暂停，精确允许后才 dispatch。

**改动点**：

- `core/agent/approvals.py`、`service.py`、`store.py`。
- `core/browser_workspace/service.py` 的 exact-target screenshot/ownership 校验。
- `app/src/renderer/components/AgentApprovalCard.vue`。
- `tests/test_agent_approvals.py`、`test_agent_approval_orchestration.py`、`test_agent_approval_screenshot.py`。

### 3.7 Browser 任务会串 tab、串目标或错误接管

**问题**：只依赖 focused tab 或 `tab_id` 不能支持两个并行任务；Chrome restart、popup、cancel、cleanup 和 foreground 操作可能影响另一个 Run。

**解决**：引入持久化 `BrowserBinding` 和 owner-scoped target ownership；所有 observe、JS、截图、foreground、Screencast、open-real-window 都要求 binding + runtime/target generation；全局最多 2 个 Run，同域写锁和 owner-aware foreground lock；旧 generation 失效并 fail-closed。

**改动点**：

- `core/browser_workspace/store.py`、`service.py`、`concurrency.py`、`models.py`。
- `core/browser_session.py`、`core/cdp_bridge.py`、`core/js_runner.py`、`core/data_sink.py`。
- `tests/test_browser_binding_store.py`、`test_browser_concurrency.py`、`test_browser_run_binding.py`、`test_js_runner_binding_ownership.py`。

### 3.8 Screencast/IPC 生命周期存在竞态

**问题**：start/stop/switch/collapse/reopen、慢消费者、晚到帧、窗口销毁和真窗口接管可能留下重复 pump、黑屏、孤儿 socket 或跨任务帧。

**解决**：Electron Main 独占 CDP media bootstrap，通过 `MessageChannelMain` 传帧；`BrowserMediaManager` 维护单 active pump、启动租约、senderFrame ownership 和 stopAll；帧队列上限为 1 且逐帧 ACK；UI collapse 只停止媒体，不改变 Run/Binding；open-real-window 使用精确 binding lease 并先安全暂停/聚焦。

**改动点**：

- `app/src/browserMediaManager.js`、`screencastPump.js`、`main.js`、`preload.js`。
- `app/src/renderer/views/BrowserWorkspace.vue`、`components/BrowserViewport.vue`、`BrowserSessionStrip.vue`。
- `app/src/renderer/utils/browserViewport.js`、`browserWorkspaceState.js`。
- `app/src/browserMediaManager.test.js`、`screencastPump.test.js`、`tests/browser-screencast-ipc.test.js`。

### 3.9 智能体布局不符合 Codex 式收起/窄窗口体验

**问题**：浏览器面板收起或窗口变窄后，聊天区和输入框没有保持底部居中；模型供应商选择在顶部，分散输入工作流。

**解决**：

- expanded 默认 Agent/Browser 约 40/60；collapsed/narrow 时聊天 rail 与 composer 使用居中底部布局，桌面 collapsed rail 最大宽度 `860px`。
- browser collapse 是 display-only，不暂停任务、不消费审批、不改变 binding；reopen 恢复当前 binding 和 split 状态。
- 模式与 provider/model 选择器放入 `AgentComposer` footer。

**改动点**：

- `app/src/renderer/views/AgentWorkbench.vue`、`BrowserWorkspace.vue`。
- `app/src/renderer/components/AgentComposer.vue`、`BrowserPanelToggle.vue`、`AgentThread.vue`、`AgentTaskStrip.vue`。
- `app/src/renderer/utils/agentComposerModels.js`、`agentWorkbenchState.js`、`browserWorkspaceState.js`。
- `tests/browser-workspace-ui.test.js`、`tests/agent-workbench-navigation.test.js`、App component/utils tests。

### 3.10 对话窗口缺少附件与 Codex 式预览

**问题**：没有受控文件选择、预览、大小/数量/类型限制、生命周期清理和 Worker 安全读取引用。

**解决**：Main 使用原生 dialog；Gateway 在隔离目录安全 staging，拒绝 symlink/非普通文件/内容与扩展不符，限制最多 10 个、单文件 20MiB；Renderer 只拿预览 DTO；Worker 只拿 turn-scoped opaque id 与 inspect endpoint，没有绝对路径和通用文件 reader；发送成功后清空选择。

**改动点**：

- `core/agent/attachments.py`、`pdf_extract_worker.py`、`store.py`、`service.py`。
- `app/src/agentAttachmentsMain.js`、`main.js`、`preload.js`。
- `app/src/renderer/components/AgentAttachmentTray.vue`、`AgentComposer.vue`。
- `app/src/renderer/utils/agentAttachments.js`。
- `tests/test_agent_attachments.py`、`app/src/agentAttachmentsMain.test.js`、attachment UI tests。

### 3.11 打包、签名、更新和供应链门槛不足

**问题**：Worker/ASAR/Python 资源、依赖 pin、secret scan、禁止工具、notice、codesign timestamp 重试和 active BrowserBinding update drain 缺乏可执行门槛。

**解决**：增加可重复的 build gates、Worker CJS self-test、ASAR/extraResources 校验、精确依赖 pin、secret/forbidden-tool scan、notice smoke gate、active binding update blockers；mac signing 对明确 timestamp 瞬时故障有限重试，`signIgnore` 仅跳过纯数据资源。

**改动点**：

- `app/scripts/agent-build-gates.js`、`build-agent-worker.mjs`、`after-pack.js`、`run-electron-builder.js`、`download-python.sh`。
- `app/build.yml`、`app/THIRD_PARTY_NOTICES.txt`、`.github/workflows/build-desktop.yml`。
- `core/api_server.py` 的 install readiness/update drain。
- `app/scripts/*.test.js`、`tests/desktop-macos-signing-notarization.test.js`、`tests/test_api_task_lifecycle.py`。

### 3.12 合入 main 后的兼容与最终流式回复

**问题**：`main@95d54952` 带来更新调度、macOS titlebar、设置页 key 状态和桌面启动测试，与功能分支在 4 个文件发生冲突；后续还发现 Worker startup recovery、assistant stream delta 持久化和重叠 provider route 问题。

**解决**：冲突合并同时保留双方语义；补齐 Worker startup recovery、assistant `message_delta` 持久化；最终用 `AsyncLocalStorage` 与 unrouted Gateway fetch 关闭并发 provider 路由问题。

**改动点**：

- 合并冲突：`app/src/main.js`、`app/src/renderer/App.vue`、`app/src/renderer/views/SettingsPage.vue`、`tests/desktop-backend-startup.test.js`。
- 后续修复：`app/src/agentWorkerSupervisor.js`、`app/agent-worker/src/providerFetch.mjs`、`gatewayClient.mjs`、`index.mjs`、`core/agent/providers.py`。
- 提交：`4bb4d507`、`a0f9b011`、`0461f037`、`1dd2ba89`。

### 3.13 双审后补强：真实产物、DTO、审批与测试隔离

**问题**：Codex 与 Grok 的独立全分支审查继续识别出九组高风险边界：Worker 虽在 ASAR 中但不在 Main 的真实 spawn 路径；子进程继承过宽环境；真窗口接管错误依赖 Screencast；审批没有冻结脚本字节；未发送附件长期残留；公开 target id 和事件 payload 可能泄漏或不可 clone；provider IPv6/disabled/compat 边缘不一致；Adapter 安装信任模型传入 hash 且不等待人类；测试模块遗留 install guard 状态造成顺序假红。

**解决**：

- Worker 同时打进 `Resources/agent-worker/index.cjs`，afterPack 与 packaged gate 从 Main 的真实路径运行 self-test；子进程环境改为跨平台执行变量 allowlist。
- 真窗口接管由可信 sender + Gateway binding 授权，即使没有活跃媒体订阅也可安全 handoff。
- 脚本审批绑定并冻结 manifest、task/probe/auth 字节；session grant 使用精确执行快照身份。
- staged attachment 增加 session/id 限定删除、24h/100-row 有界 GC 和 submit 失败清理。
- Renderer 只拿 sender-scoped、TTL、one-shot、容量有界的 `tabref_`；Agent/API/Renderer public DTO 统一做 clone-safe allowlist/denylist 规范化，内部 audit 保留原始 payload。
- Provider 修复 IPv6 proxy bracket、compat-driven tool choice 与 disabled provider 的 bootstrap/save/copy/refresh/test fail-closed，disabled 路径不读凭证、不解析网络。
- `author.install_adapter` 由服务端生成验证 descriptor/hash，创建 `local_write/local_only` 审批并等待 `allow_once`；批准后再次验证精确 hash，copy-only/no-overwrite。`allow_session` 被后端拒绝，product cancel/interrupt 会终结 ticket/waiter，late allow 不能产生副作用。
- `TaskInstanceRunApiTests` 每例隔离并恢复原始 `runtime_install_guard`，关闭稳定复现的跨模块状态污染，不改变生产 readiness 语义。

**改动点**：

- 打包与进程：`app/build.yml`、`app/scripts/after-pack.js`、`app/scripts/agent-build-gates.js`、`app/src/agentWorkerProcess.js`。
- Browser/DTO：`app/src/browserMediaManager.js`、`app/src/opaqueTabRefs.js`、`app/src/agentEventDto.js`、`app/src/main.js`、`core/agent/capabilities/chrome.py`、`core/api_server.py`。
- 审批与附件：`core/agent/service.py`、`store.py`、`approvals.py`、`attachments.py`、`capabilities/author.py`、`app/src/renderer/components/AgentApprovalCard.vue`、`AgentComposer.vue`。
- Provider：`core/agent/provider_network.py`、`providers.py`、`app/agent-worker/src/runtimeAdapter.mjs`、`index.mjs`。
- 关键回归：`tests/test_agent_author_tools.py`、`test_agent_approval_orchestration.py`、`test_agent_attachments.py`、`test_agent_providers.py`、`test_task_instance_run_api.py` 及对应 App/Node 测试。
- 提交范围：`1377f81e..e465772f`；任务级最终复审均为 `0 Critical / 0 Important`。

### 3.14 最终双审 closure：产品审批链、公开审计上下文、global-unicast 与 preload fallback

**问题**：在 `cd3d0076` 的独立 Codex/Grok 复核中仍确认四组有效边界缺口：产品 HTTP 审批决定绕过 `AgentService`，导致 Adapter 安装 waiter 不会被正确唤醒且 `allow_session` 可误入；Main→Renderer 审批 DTO 丢失公开 opaque binding 与安全 Adapter 审计信息；internet 直连 predicate 未拒绝 CGNAT 等所有 non-global 地址；preload fallback 可从 query/localStorage/status 接受任意 API base，并曾允许绝对 request URL 携带本地 API token 或 provider body。

**解决**：

- 产品审批路由统一调用 `AgentService.decide_approval()`；安装审批的 allow/reject/invalid decision 与真实 waiter/副作用保持一致，普通审批仍只返回 public DTO。
- `browser_binding_id` 作为公开 opaque identifier 贯通 Main sanitizer、event reducer 与 Browser Workspace；Adapter 审批只公开 `adapter_id`、`version`、安全相对 `files` 和服务端 `content_hash`，并在 Python、JavaScript 和显示层过滤绝对路径、遍历、Windows 路径、URL、控制字符与私有 hash/generation/nonce/credential。
- internet direct egress 改为只接受 `ipaddress.ip_address(address).is_global`；CGNAT literal/resolver 均拒绝，同时 loopback proxy 仍在目标 DNS 前返回，不受本机 Fake-IP 影响。
- 新增 preload URL 安全 helper：只接受带显式有效端口的 `http://127.0.0.1`、`http://localhost`、`http://[::1]`；拒绝任意 scheme absolute URL、scheme-relative 与反斜杠 request path；unsafe query/storage/status 不得持久化，unsafe stored base 立即删除，且 URL 必须在取 token、序列化 body、fetch 前完成验证。

**改动点**：

- 审批产品链：`core/api_server.py`、`core/agent/service.py`、`tests/test_agent_author_tools.py`、`tests/test_agent_approvals.py`。
- 公开 DTO/UI：`core/agent/event_dto.py`、`app/src/agentEventsMain.js`、`app/src/agentEventDto.js`、`app/src/renderer/components/AgentApprovalCard.vue` 及对应 Python/Node/UI 测试。
- Provider 网络：`core/agent/provider_network.py`、`tests/test_agent_provider_network.py`。
- Preload fallback：`app/src/preloadApiSecurity.js`、`app/src/preloadApiSecurity.test.js`、`app/src/preload.js`。
- 计划与提交：`docs/superpowers/plans/2026-07-13-agent-browser-workspace-final-dual-review-closure.md`；`422cb2cc..6ca2db36`。四个任务最终复审均为规格符合、质量 Approved、`0 Critical / 0 Important / 0 Minor`。

### 3.15 preload 测试契约、CWD 与 Electron sandbox 兼容

**问题**：最终 closure 后，Root Node 中两条 preload 安全测试仍断言旧实现；App preload harness 假定测试总从仓库根运行，从 `app/` CWD 会出现 6 个 `ENOENT`；更关键的是 Electron 43 的 sandboxed preload 无法解析相对 `require('./preloadApiSecurity')`，真实 Renderer 因 preload 加载失败而错误安装 dev bridge。

**解决**：

- 更新 Root Node 契约，使其验证当前 hardened loopback fallback，而不是过期源码形状。
- App test 使用由测试文件位置解析的绝对 preload 路径，从 repo root 与 `app/` CWD 都运行同一生产文件。
- 将 URL 安全逻辑收回单文件 `preload.js`，生产 preload 只 `require('electron')`，保持 `contextIsolation`、renderer sandbox 与 `nodeIntegration:false`；没有用 `sandbox:false` 绕过。

**改动点**：

- `tests/agent-workbench-navigation.test.js`、`tests/agent-preload-fallback-security.test.js`。
- `app/src/preload.test.js`、`app/src/preload.js`；删除 `app/src/preloadApiSecurity.js`。
- 计划与提交：`33ec771a..4ebf6793`；三项 fresh task review 均为 `0 Critical / 0 Important / 0 Minor`。

### 3.16 真实 turn 完成但聊天窗口仍为空

**问题**：真实 UI 发送 `只回复：LIVE-IPC-OK` 后，Gateway 已创建 turn、Worker 已产生 5 个 `message_delta` 并进入 `completed`，但 public event 中每个增量只剩 `role`；同时成功提交路径没有把 user prompt 投影到会话，所以界面最终显示 0 user / 0 assistant。

**根因**：公开事件 allowlist 与生产 Worker 的实际 payload `{message_id, role, delta}` 不一致；安全测试只覆盖 `{text}` fixture，未做 Worker→Gateway→Main→reducer 的 joined contract。Renderer 又只在 fixture 中显示 user bubble，产品提交链没有对应状态更新。

**解决**：

- Python 与 JavaScript DTO 精确允许 `message_id`、`delta`、`content`，不放宽任何 private-key/clone-safe/evidence/approval 规则。
- `applyTurnQueued(state, sessionId, turn, userContent)` 在 `startTurn` 成功后追加唯一 `user-<turn_id>`，重复投影不会重复；启动失败不追加。
- 新增 Worker HTTP event→public GET、Main protection→Renderer reducer、accepted user projection 三层回归。
- 真实 Electron 当前 HEAD 再发消息：1 user、1 assistant、assistant 含 `LIVE-IPC-OK`，3 秒内 `completed`，页面与控制台 clone/Fake-IP/preload/dev-token/连接错误均为 0。

**改动点**：

- `core/agent/event_dto.py`、`tests/test_agent_api.py`。
- `app/src/agentEventDto.js`、`app/src/agentEventsMain.test.js`。
- `app/src/renderer/utils/agentWorkbenchState.js`、`AgentWorkbench.vue` 及对应测试。
- 计划与提交：`docs/superpowers/plans/2026-07-14-agent-live-message-rendering.md`；`db5613e8..d1c978cb`；fresh task review 为规格 `PASS_WITH_CONTROLLER_CHECK`、质量 `PASS`、`0 Critical / 0 Important / 0 Minor`，controller 已关闭真实 Electron check。

### 3.17 最终全分支审查补强：启动孤儿恢复、补偿事务与真实附件送模

**问题**：在 `f6d14c53` 的 Codex/Grok 独立全分支审查与控制器复核中，又确认了四条跨进程断链：Gateway 重启只恢复 prepared intent，残余 `queued/running/awaiting_approval` turn 会继续占用 token、安装审批和附件；Electron Main 的 create-turn → issue-token → spawn-worker 不是事务，后两步失败可留下活跃 turn；start-turn 原始对象和 attachment-only submit 的公开投影不完整；最关键的是附件虽然完成 staging/bind，却没有被送入真实 provider messages。

**解决**：

- Gateway startup 固定先恢复 prepared intent，再事务性把残余 active turn 标为 `interrupted`，写 public `turn_status`、撤销 worker token、终结 `author.install_adapter` ticket/waiter，并清理终态附件；重复恢复幂等，持久化错误 fail-closed。
- 新增 `app/src/agentStartTurn.js` 隔离 Main 编排：token/Worker 启动失败时先本地 abort，再对 Gateway `/interrupted` 做有界重试；公开返回值改为显式 DTO allowlist。若两路清理仍失败，Renderer 可见的 Error message 保留脱敏原错误并附固定 cleanup 状态；raw `Error.cause`、token 和路径不能穿过 structured clone。
- attachment-only submit 保持空 content，不再暗塞 `start`；成功后以 `user-<turn_id>` 幂等显示 `已发送 N 个附件`，启动失败不产生幽灵消息。
- Worker 在首次 provider request 前、每个 ref 最多一次调用现有 turn-token inspect：真实 `binary/base64` 图片、`pdf_text`、`spreadsheet_preview`、`metadata_only` 和安全错误结构分别物化为 Pi content block；tool round 复用同一 messages，不重复读附件。
- 文本按 UTF-8 byte 执行 64 KiB/文件、256 KiB/turn，并为图片省略说明保留 2 KiB；图片与文本预算分离，Worker 设 8 MiB/图片、10 MiB/turn 原始字节上限，同时继续受 Gateway `read.max_bytes` 约束。截断、非法 base64、单图/总量超限一律不发送 image block，只输出有界固定省略说明；显式 `images:false` 始终保持 text-only。
- XLSX 本地 sheet/row/cell/value/name 省略全部带 `[内容已截断]`；backend 任意 error、绝对路径、inspect endpoint、token、credential 和 raw body 都不会进入 provider/public output。

**改动点**：

- Gateway：`core/agent/store.py`、`core/agent/service.py`、`core/api_server.py`、`core/agent/providers.py` 及对应 Python 回归。
- Main/Renderer：`app/src/agentStartTurn.js`、`app/src/main.js`、`app/src/renderer/utils/agentWorkbenchState.js` 及对应测试。
- Worker：`app/agent-worker/src/runtimeAdapter.mjs`、`providerRegistry.mjs` 及真实 schema/预算/clone 边界测试。
- 裁决与计划：`docs/superpowers/reviews/2026-07-13-agent-browser-workspace-final-review-adjudication.md`、`docs/superpowers/plans/2026-07-13-agent-browser-workspace-final-review-remediation.md`。
- 提交范围：`65e2c90c..0fed215b`。前两次任务审查分别返回 `0/4/0`、`0/2/0` 并触发 RED/GREEN 修复；第三位 fresh reviewer 最终 Spec PASS、Quality PASS、`0 Critical / 0 Important / 0 Minor`。控制器 fresh 复验为 Python `116/116`、Root/Main `49/49`、Worker materialization `12/12`、App `432/432`。

### 3.18 Inline 自查补强：启动恢复的跨事务 crash consistency

**问题**：`AgentService.recover_interrupted_turns()` 原先先调用 store，把 active turn、token 和公开状态提交为 `interrupted`，然后才在另一个持久化步骤终结 pending Adapter 安装审批。若第二步写入失败，turn 已经是终态；下一次启动只枚举 active turn，无法再发现并清理遗留的 pending 安装审批与 waiter。

**根因**：恢复顺序把“可重试枚举条件”提前消费了。两个持久化步骤不是同一事务，但旧实现先提交不可逆的 turn 终态，导致后续审批清理失败时失去重试入口。

**解决**：先通过 `list_active_turns()` 枚举 active turn，并逐一终结 pending Adapter 安装审批；只有全部审批清理成功后，才调用 store 把 turn/token 原子恢复为 `interrupted` 并清理终态附件。审批持久化失败时 turn 保持 active，下一次启动仍能完整重试；成功路径继续保持幂等。

**RED/GREEN**：新增回归先证明旧顺序在模拟审批持久化失败后得到 `turn=interrupted`、`approval=pending`；调整顺序后，同一故障保持 `turn=awaiting_approval`，第二次恢复同时得到 turn/approval `interrupted`，waiter 失败并且 Adapter 目录无副作用。`AgentAuthorInstallApprovalTests` 聚焦套件 `13/13`，最终 Python 全量 `873`、跳过 `1`、失败 `0`。

**改动点**：

- `core/agent/service.py::AgentService.recover_interrupted_turns()`。
- `tests/test_agent_author_tools.py::test_startup_recovery_retries_install_approval_cleanup_before_terminalizing_turn()`。
- `tests/test_agent_api.py` 同步 Worker bootstrap 私有 provider 期望，纳入附件 materialization 已存在的 `input_capabilities` 字段，避免精确断言把合法内部字段误报成泄漏。

## 4. 当前验证证据与待跑门槛

2026-07-13 Inline closure 在包含本轮未提交修复的最终工作树上重新取得以下 fresh 证据；提交后 reviewer 仍需按最终 HEAD 独立复核：

- Python 全量：`PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_*.py'` → `Ran 873 tests in 45.497s`，`OK (skipped=1)`。
- 根目录 Node 全量：`node --test --test-reporter=tap tests/*.test.js` → `870/870`，失败/跳过均为 `0`。
- Electron App 全量：`cd app && npm test` → `432/432`，失败/跳过均为 `0`。
- 供应链：`cd app && npm audit --omit=dev` → `found 0 vulnerabilities`。
- Vite production build：PASS；仅保留已知的 `>500 kB` chunk warning，主 JS 约 `2,485.88 kB`、gzip `759.67 kB`。
- Worker：fresh build 为 `684621 bytes`，自检返回 `agent-worker.v1`。
- Agent build gates：`pi-dependencies`、`license-notices`、`secret-scan`、`forbidden-tool-scan`、`asar-config`、`packaged-asar-artifacts`、`size-budgets`、`cjs-self-test` 全部 PASS。
- fresh macOS arm64 directory package：PASS；包内真实 Worker 自检返回 `agent-worker.v1`，打包后再次执行全部 build gates PASS。
- 签名：`codesign --verify --deep --strict --verbose=2 app/dist/mac-arm64/抓虾.app` PASS；`Identifier=com.crawshrimp.app`，Developer ID/Team ID 为 `yicheng xing (62AR7GLNK3)` / `62AR7GLNK3`。
- notarization：明确未运行；electron-builder 输出 `skipped macOS notarization`。这仍是 G2 blocker，不能由本地 codesign 替代。
- 最终源码 Electron：旧混合进程退出后，从当前 worktree 启动 fresh Main/Renderer/Worker；`18765` 后端、`9222` managed Chrome 与 `9223` Electron 调试端口的进程 cwd/owner 均属于当前 worktree。
- 原生附件现场回归：选择安全 TXT 后预览显示 `inline-e2e-attachment.txt 文档 · 22 B`；attachment-only 发送后出现 user 气泡 `已发送 1 个附件`，模型回复读到 `INLINE ATTACHMENT E2E`，状态为 `任务已完成`，附件托盘清空。完整 UI tree 没有 clone、Fake-IP、连接或 preload 错误；安全测试文件随后已删除。
- 收起布局现场回归：浏览器预览收起后 conversation rail 与 composer 底部居中；provider/model selector 位于 textarea 下方 footer，附件入口保持可用。
- main 同步：本轮开始时 fresh fetch 后 `origin/main=95d54952`，且 `git merge-base --is-ancestor origin/main HEAD` 为真，因此同步是 no-op，没有制造空 merge commit。
- 审查方式：本轮按用户指令仅做 Inline 自查和验证，没有执行最终 Codex/Grok 双审。更早 review 仅是历史证据；最终提交的独立 clean-room review 由同目录 review prompt 交接给下一 agent。

G1 结论：当前源码、自动化、构建、打包和本机 Electron 验收门槛 PASS，可作为 source merge candidate 交给下一位独立 reviewer；未发现仍开放的 Critical/Important。G2 结论仍为 NOT READY，见下一节。

## 5. 尚未完成且不得误报的 G2 门槛

以下不是当前 source/G1 code review 可以替代的项目：

- 真实 Windows x64 首装、启动、中文路径、端口占用和企业安全软件验收。
- 真实 Windows installer/update drain/覆盖安装/SQLite migration。
- Windows 30 分钟 CPU/RSS/Screencast 性能。
- macOS notarization 与发布产物 readback。

因此当前可以审查和判断 G1/source merge readiness，但不能只凭本机测试宣称 desktop release/G2 完成。

## 6. 下一轮 reviewer 必须重点检查

1. Public Renderer DTO 是否仍可能包含 key、token、绝对路径、CDP websocket、target/generation。
2. Provider direct/proxy route、redirect、origin、AsyncLocalStorage 并发与 Gateway unrouted fetch 是否有绕过。
3. Prepared intent、allow-session、重复决策、崩溃/取消/恢复是否恰好一个终态。
4. BrowserBinding ownership、popup/child target、Chrome restart、两任务并发、foreground/cleanup 是否串任务。
5. Screencast start/stop/switch/collapse/reopen/open-real-window 是否存在迟到帧、孤儿 pump/socket 或错误 target。
6. Attachment staging 是否有 symlink/TOCTOU/path leak/类型伪装/跨 turn 复用。
7. UI 是否满足底部居中 composer、footer provider selector、预览、收起不影响任务语义。
8. build gates 是否检查真实产物而非只检查源码字符串；notice 只可称 smoke gate。
9. 合并 `main` 的四个冲突文件是否同时保留 update/titlebar/key 状态与 Agent/Browser 行为。
10. `author.install_adapter` 是否只接受服务端 descriptor/hash，等待人类 `allow_once`，并在 reject/expire/cancel/interrupt/late allow/重复调用下保持零副作用。
11. HTTP/UI 审批决定是否始终经 `AgentService.decide_approval()`，普通与安装审批是否都只返回 public DTO 且正确终结 waiter。
12. `browser_binding_id` 是否作为公开 opaque id 保留，同时 Adapter files/content hash 是否经过 Python、Main/Renderer 和显示层的同等过滤。
13. Provider internet direct route 是否只接受 global-unicast，且 loopback proxy 分支仍完全跳过目标 DNS。
14. preload fallback 是否只能连接显式端口 loopback HTTP，是否在读取 token/序列化 provider body 前拒绝 unsafe base 与所有 absolute request URL，并清除不安全 stored state。
15. sandboxed preload 是否保持单文件/仅 Electron 内建模块依赖，并且 Root/App 测试没有恢复 CWD 或源码形状假设。
16. 生产 Worker 的 `{message_id, role, delta}` 是否经 Gateway public DTO、Main protection 与 reducer 完整保留，同时 token/credential/private material 仍被剥离；每个成功 turn 是否恰好一条 user prompt，失败/重复投影不得产生幽灵或重复消息。
17. Gateway startup 是否严格按 prepared intent → residual active turn 顺序恢复，并对 `queued/running/awaiting_approval` 撤销 token、终结安装审批与附件；Main create/token/spawn 任一步失败是否保持原错、补偿有界且 cleanup 状态跨 Electron IPC 可见而不泄露 raw `Error.cause`。
18. Worker 是否消费 Gateway 的真实 `binary/base64`、`pdf_text`、`spreadsheet_preview` 等结构；完整大于 64 KiB 的图片不得套用 text budget，任何截断/非法/超单图/超总量图片不得成为 image block，文本与图片总预算、XLSX 局部省略标记和 text-only 模型行为必须一致。
19. 启动恢复是否始终先终结 pending Adapter 安装审批、再把 active turn/token 提交为终态；任一审批持久化失败后是否保留 active turn 作为下一次启动的可重试枚举入口，并检查其他跨事务 cleanup 是否存在同类顺序缺口。

## 7. 审查与修复规则

- 审查阶段只读，不切 HEAD、不 stage、不修改、不清理运行目录、不 push/PR。
- 每条 finding 必须给出 `file:line`、触发场景、影响、现有测试为何没挡住、最小修法和回归测试。
- 外部 reviewer 的结论必须由 Codex 对照源码和可复现实验核验，不能直接采信。
- 有效 Critical/Important 必须先写失败回归测试，再做最小修复，然后独立复审。
- G1 与 G2 必须分开给 verdict。
- 本轮最终 closure 因用户要求采用 Inline Execution，没有新的 Codex/Grok 双审；下一 reviewer 必须对最终 HEAD 独立判断，不能继承历史 `0/0/0`。
