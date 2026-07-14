# 下一 Agent 全分支 Clean-room Code Review Prompt

你是 Crawshrimp `codex/agent-browser-workspace` 分支的独立高级代码 reviewer。请做 clean-room 全分支审查：不要相信既有 reviewer 结论，不要根据测试数量直接判定安全，也不要修改代码。

## 工作区与范围

- Worktree：`/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
- Branch：`codex/agent-browser-workspace`
- Inline closure 修改前 HEAD：`474310680254fab1829f3fc380090d781cde11d5`；启动恢复修复与交接文档会形成新的提交，因此必须现场重取最终 `HEAD`，不得只审 `47431068` 或更早的 `0fed215b`。
- 当前记录 `origin/main`：`95d549527891c377f1d82444c1f22d8736021baa`
- 完整审查包：使用 controller 在 dispatch 时提供的最新绝对路径；如果路径或 HEAD 不一致，运行 Superpowers `review-package "$BASE" HEAD` 重新生成，不得使用旧的 `b6f1b8ab` 包。
- 改动总结：`/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace/docs/superpowers/reviews/2026-07-13-agent-browser-workspace-change-summary.md`
- Closure 方式：用户已暂停 subagent/Grok，上一轮只做了主代理 Inline 自查与验证，没有对最终提交运行 Codex/Grok 双审。你就是最终提交的下一位独立 clean-room reviewer；更早的 PASS/`0/0/0` 只能作为历史线索，不能继承。

先重新执行并记录：

```bash
cd /Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace
BASE=$(git merge-base origin/main HEAD)
git rev-parse HEAD origin/main "$BASE"
git status --short --branch --untracked-files=no
git diff --check "$BASE"..HEAD
```

如果实际 HEAD 或 base 漂移，使用新范围重新生成 package，不要继续盲审旧包。

## 不可违反的边界

1. 审查只读：不得 edit、stage、commit、checkout、reset、clean、push、merge 或创建 PR。
2. 不得触碰或读取敏感内容，不得删除这两个隔离运行目录：
   - `.crawshrimp-dev-agent-browser/`
   - `.electron-user-data-agent-browser/`
3. 不得输出、记录或提交 API key、token、credential、CDP websocket。
4. 不得杀死不属于本 worktree 的 Electron/Chrome/后端进程。
5. 不得把本机测试或 codesign 当成 Windows/notarization G2 证据。

## 权威需求与设计

完整阅读：

- `docs/superpowers/reviews/2026-07-13-agent-browser-workspace-change-summary.md`
- `docs/superpowers/plans/2026-07-12-agent-browser-workspace.md`
- `docs/superpowers/plans/2026-07-13-agent-browser-workspace-clean-room-remediation.md`
- `docs/superpowers/plans/2026-07-13-agent-browser-workspace-dual-review-remediation.md`
- `docs/superpowers/plans/2026-07-13-agent-browser-workspace-final-dual-review-closure.md`
- `docs/superpowers/plans/2026-07-13-electron-sandbox-preload-compatibility.md`
- `docs/superpowers/plans/2026-07-14-agent-live-message-rendering.md`
- `docs/superpowers/reviews/2026-07-13-agent-browser-workspace-final-review-adjudication.md`
- `docs/superpowers/plans/2026-07-13-agent-browser-workspace-final-review-remediation.md`
- `docs/superpowers/specs/2026-07-12-crawshrimp-agent-runtime-design.md`
- `docs/superpowers/specs/2026-07-12-crawshrimp-browser-workspace-design.md`
- `docs/superpowers/specs/2026-07-12-agent-browser-workspace-ui-brief.md`
- `docs/superpowers/verification/2026-07-12-agent-browser-workspace.md`

## 必须逐域审查

### A. Gateway、Worker、Provider、Credential

- Gateway 是否仍是 session/turn/event/approval/persistence/side-effect 唯一权威。
- Worker 是否仅拿到当前 turn、选中 provider、短期 credential 与受控 network route。
- key/token/origin/route 是否可能进入 public API、Renderer、SQLite、checkpoint、日志或异常。
- direct/proxy/HTTP CONNECT/redirect/DNS/Fake-IP/credential-origin 是否 fail-closed 且不过度拒绝。
- 重叠 turn 的 `AsyncLocalStorage` provider route 与 Gateway unrouted fetch 是否隔离。
- custom provider compat/config 更新、模型刷新、测试、1XM flat tool choice 是否正确。
- internet direct route 是否对 literal/resolver 地址都只允许 global-unicast；CGNAT、benchmark/Fake-IP、private/reserved 等 non-global 地址必须拒绝，而 loopback proxy route 不得提前解析目标 DNS。

### B. 工具、Policy、审批、prepared intent

- 是否存在 shell、通用 read/write/file、`pi-coding-agent` 或 direct-run 绕过。
- search/inspect/claim/run 参数、capability ref 与输出 ref 是否强绑定。
- allow-once/allow-session/reject/expire/cancel/crash/restart/重复决策是否事务化且恰好一个终态。
- approval/evidence 是否绑定 args hash、nonce、session/turn、binding、runtime/target generation。
- session grant 是否会跨错误 session、provider、evidence 或不可逆操作复用。
- `author.install_adapter` 是否只信任服务端计算的 descriptor/hash，真实等待人类 `allow_once`，批准后立即复验；`allow_session`、reject、expire、cancel、interrupt、late allow、重复调用是否均 fail-closed/no-overwrite。
- 产品 HTTP/UI 审批决定是否统一进入 `AgentService.decide_approval()`；普通审批响应是否仍经 public DTO，安装审批是否正确唤醒/终结 waiter。
- Adapter 审批公开上下文是否仅包含 opaque `browser_binding_id`、`adapter_id`、`version`、安全相对 `files` 与服务端 `content_hash`，并在 Python/Main/Renderer/UI 同时拒绝路径、URL、控制字符、nonce、generation、credential 和私有 hash。

### C. BrowserBinding、CDP、并发、Screencast

- 两个 Run 是否可能串 tab、popup、child target、foreground 或 cleanup。
- Chrome restart 后旧 generation 是否失效；focused tab 不得成为执行权威。
- BrowserBinding mutation/release/open-real-window 是否要求正确 owner/session lease。
- start/stop/switch/collapse/reopen 是否始终单 active pump、queue<=1、逐帧 ACK。
- MessagePort、senderFrame、晚到帧、slow consumer、CONNECTING socket、窗口销毁是否正确清理。
- collapse 必须只影响媒体显示，不能暂停任务、释放 binding 或消费审批。

### D. IPC 与公开 DTO

- 所有返回 Renderer 的对象是否 structured-clone safe。
- public status/event/approval/binding/attachment 是否采用 allowlist。
- 不得泄露 key、token、绝对路径、CDP websocket、target id、runtime/target generation、PID/profile 等私有字段。
- preload 是否只暴露产品级安全 API，不能暴露任意 CDP/media bootstrap。
- preload token-bearing HTTP fallback 是否只接受带显式有效端口的 `http://127.0.0.1`、`http://localhost`、`http://[::1]`；unsafe query/storage/status 必须忽略或删除，任意 absolute/scheme-relative/backslash request URL 必须在取 token、序列化 body 和 fetch 前拒绝。
- unknown event 与 approval hydration 是否在保留安全业务字段时递归剥离 snake/camel/mixed private key，并保持 structured-clone safe。
- 生产 Worker `message_delta` 的 `message_id`、`role`、`delta` 是否经过 Gateway public DTO、Main protection 与 Renderer reducer 后仍完整，`content` 是否只作为 clone-safe 公共消息字段；token/credential/path/CDP/target/generation 必须继续剥离。
- 成功 `startTurn` 后是否按 session/turn 只投影一次 `user-<turn_id>`；启动失败、重复 queued projection 或跨 session/turn 不得产生幽灵/重复 user 消息。
- `create turn → issue worker token → spawn worker` 任一步失败后，Main 是否本地 abort 并有界重试 Gateway interrupt；两路仍失败时 Renderer 可见 message 是否保留脱敏原错和固定 cleanup 状态，同时 `Error.cause`、stack、enumerable props 不得携带 raw token 或绝对路径。
- sandboxed preload 是否仅依赖 Electron 内建模块，不能恢复相对本地 `require()` 或用 `sandbox:false` 绕过；测试必须同时从 repo root 与 `app/` CWD 读取同一生产 preload。

### E. 附件与 UI 产品语义

- symlink、TOCTOU、文件类型伪装、20MiB、10 文件、跨 session/turn、terminal cleanup 是否安全。
- Worker 是否只有 opaque attachment id + bounded inspect，没有 path 或通用 reader。
- Gateway startup 是否先恢复 prepared intent，再终结残余 `queued/running/awaiting_approval` turn，并在同一恢复语义里撤销 worker token、终结安装审批/waiter、清理终态附件；重复启动必须幂等，持久化异常必须 fail-closed。
- 特别核验本轮 crash-consistency 修复：pending Adapter 安装审批必须在 turn 被 store 提交为 `interrupted` 之前终结；模拟审批持久化失败后 turn 必须保持 active，使下一次启动还能枚举并完整重试。检查 `core/agent/service.py::recover_interrupted_turns()` 与 `test_startup_recovery_retries_install_approval_cleanup_before_terminalizing_turn`，并判断其他审批/附件清理失败是否还有同类“先消费重试入口”的跨事务缺口。
- Worker 是否真实识别 Gateway 的 `binary/base64`、`pdf_text`、`spreadsheet_preview`、`metadata_only` 与错误结构，并在首个 provider request 前每个 ref 最多 inspect 一次、后续 tool round 复用同一 materialized messages。
- 完整大于 64 KiB 的图片是否使用独立 image budget；truncated、非法/noncanonical base64、超单图/超总量图片是否永不进入 image block且有安全省略说明。文本总量必须按 UTF-8 byte ≤256 KiB，图片原始字节总量必须有界，显式 `images:false` 必须优先且不得读取图片内容。
- XLSX sheet/row/cell/value/name 的本地省略是否统一标记截断；backend raw error、绝对路径、inspect endpoint、token、credential、attachment raw body 不得进入 provider/public output。
- expanded/collapsed/narrow 是否保持底部居中 composer；collapsed desktop rail 最大宽度 860px。
- provider/model selector 是否位于 composer footer。
- PNG/JPEG/WebP/PDF/TXT/MD/CSV/XLSX 预览、错误与发送后清空是否一致。
- “直播中”、任务状态、审批按钮语义不得互相混淆。
- 浏览器预览收起时 conversation rail、composer 与 Agent workbench 必须同中心，composer 贴近底部；provider/model 选择必须在 textarea 下方 footer，附件入口保持可用。

### F. main 合并、打包、更新、供应链

- 重点审查 merge `4bb4d507` 的四个冲突文件：`app/src/main.js`、`App.vue`、`SettingsPage.vue`、`tests/desktop-backend-startup.test.js`。
- 同时保留 update scheduler、macOS titlebar、image key status 与 Agent/Browser 功能。
- Pi/Worker 依赖 pin、ASAR、extraResources、secret scan、forbidden tool、notice、size/self-test gate 是否检查真实产物。
- codesign timestamp retry 是否只针对明确瞬时错误；`signIgnore` 不得漏签可执行/native 文件。
- update drain 是否真实覆盖 active/paused/human-controlled BrowserBinding。
- packaged Worker 是否同时存在于 Main 真正 spawn 的 `Resources/agent-worker/index.cjs`，且 Worker 子进程环境为 allowlist 而非继承应用/provider/proxy secrets。

## 审查方法

不要只搜索关键词。对高风险链路至少做一次端到端静态追踪：

1. Renderer action → preload → Electron Main → Gateway route → service/store/worker。
2. Worker provider request → provider route → proxy/direct fetch → Gateway event/tool callback。
3. tool approval → evidence → decision → prepared intent claim → BrowserBinding side effect → terminal cleanup。
4. watch request → Main media bootstrap → CDP target → frame/ACK → switch/collapse/stop/open-real-window。
5. file dialog → Main protection → Gateway staging → SQLite ref → Worker bounded inspect → terminal cleanup。

可运行只读测试和构建，但不要修改 fixture 来让测试通过。建议验证：

```bash
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_*.py'
node --test tests/*.test.js
cd app
npm audit --omit=dev
npm test
npm run vite:build
node scripts/build-agent-worker.mjs
node dist/agent-worker/index.cjs --self-test
node scripts/agent-build-gates.js
```

上一轮 Inline closure 在包含最终未提交修复的工作树上记录了以下 fresh 基线：Python `873`（跳过 `1`）、Root Node `870/870`、App `432/432`、audit `0 vulnerabilities`、Vite PASS（仅已知大 chunk warning）、Worker `684621 bytes` 且 `agent-worker.v1` self-test PASS、8 项 agent build gates PASS、fresh arm64 directory package PASS、包内 Worker self-test PASS、macOS strict codesign PASS。你仍需在现场最终 HEAD 上复跑与你的 verdict 相称的门槛；不要把这些 pre-commit 工作树结果直接替代最终提交验证。

同一 Inline closure 已在 fresh 最终源码 Electron 中完成原生附件点击：TXT 预览为 `文档 · 22 B`，attachment-only turn 出现 `已发送 1 个附件` user 气泡，assistant 读到 `INLINE ATTACHMENT E2E`，turn completed，托盘清空；完整 UI tree 无 structured-clone、Fake-IP、连接或 preload 错误。浏览器预览收起后 rail/composer 底部居中，provider/model 在 textarea 下方 footer。该安全 TXT 已删除。请把这当作需要复核的运行证据，不要用它替代源码审查。

## 报告格式

输出一份完整 Markdown 报告，必须包含：

1. Reviewed base/head、范围与工作区状态。
2. Architecture/data-flow summary，证明你读了真实链路。
3. Strengths。
4. Critical。
5. Important。
6. Minor。
7. Test/build evidence。
8. Known external G2 blockers。
9. `G1 Ready to merge: Yes/No`。
10. `G2 Ready for desktop release: Yes/No`。
11. 最小修复顺序。

每条 finding 必须具备：

- `file:line`
- 可复现/可触发场景
- 实际影响
- 根因链
- 为什么现有测试没有挡住
- 最小修复建议
- 必须新增的回归测试
- 严重级别依据

如果没有 Critical/Important，也必须明确写 `None`，并说明为什么关键链路足以支撑 G1 verdict。审查阶段不要直接修复。
