# Crawshrimp P0-P5 Checkpoint Handoff

## 1. 接手结论

本轮已经把通用智能体 onboarding、内嵌浏览器交互、紧凑进度 UI、Temu 路由和安全记忆等改动提交，并把本地 `main` 的 v2.2.1 更新合并到独立分支。

当前代码与全套自动化验证均通过，开发 Vite、后端和 Electron 也已用合并后代码重新启动并保持运行。真实应用壳可见且不是黑屏。

但不要把这个 checkpoint 描述成“P0-P5 已全部真实验收”。当前真实验收只覆盖 P0 的 one-off、solidify 到安装审批边界、审批证据，以及 P2 的安全记忆写入与跨 turn 复用。P1、P3、P4、P5 的 application-shell/L2 场景仍待下一会话继续；Temu 真实登录和真实 Excel 导出也仍未完成。

## 2. Git 与工作区

- 工作树：`/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
- 分支：`codex/agent-browser-workspace`
- 本轮功能 checkpoint：`38169f33 feat(agent): checkpoint onboarding and embedded browser hardening`
- 合并来源：本地 `main`，提交 `e3382435 test: align AI video workflow UI assertions`
- merge commit：`fc2cfad0 Merge branch 'main' into codex/agent-browser-workspace`
- 本交接文档作为 merge commit 之后的独立 docs commit 提交；接手时以 `git rev-parse HEAD` 为准。
- 没有 push、PR、merge 回主分支或 worktree 清理。

接手前必须重新执行：

```bash
cd /Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace
git status --short --branch
git rev-parse HEAD
git reflog -5
ps -axo pid,ppid,command | rg '/\.worktrees/agent-browser-workspace'
```

如果 HEAD、reflog 或进程归属与本文不一致，先停下核实，不要直接覆盖。

## 3. 本轮改动摘要

### Gateway / Worker

- 固化 onboarding 确定性链路：`browser.observe -> knowledge.search -> scripts.search -> explore review`。
- one-off 选择可继续原 turn，不再只停留在 review 卡片。
- solidify 选择可进入 `draft -> validate -> install approval`，安装仍 fail closed。
- 安全 preference 会自动写入 memory，并在后续 turn 复用。
- “导出 Temu 近7天商品流量”可映射到 Temu 最近 7 天参数；发现 stale capability 时会重新搜索和绑定。
- memory 工具默认暴露，capability graph、goal、approval evidence 和 author lifecycle 均补了约束与测试。

主要代码：

```text
app/agent-worker/src/intentPlanner.mjs
app/agent-worker/src/runtimeAdapter.mjs
app/src/agentExploreChoice.js
core/agent/capability_graph.py
core/agent/goals.py
core/agent/service.py
core/agent/tool_harness.py
core/agent/tool_registry.py
core/api_server.py
```

### Browser / Electron

- 原生 `WebContentsView` 支持 popup 新页面、opener 恢复和级联关闭。
- 安装 Chromium UA fallback，避免站点只看到 Electron UA。
- 隐藏页面也可截图，审批证据不再依赖当前可见 surface。
- 登录等待不再因 5 分钟超时直接终止，并会跟踪 popup/新页面。
- browser control lease 到期后可重新取得人工控制，错误提示更明确。
- stale backend 先发 `SIGTERM`，无响应再升级 `SIGKILL`。
- 内嵌浏览器输入 relay、绑定恢复、popup 和 screenshot 均增加了回归测试。

主要代码：

```text
app/src/backendTermination.js
app/src/browserInputRelay.js
app/src/embeddedBrowserRuntime.js
app/src/main.js
core/browser_workspace/service.py
core/browser_workspace/store.py
tests/test_browser_input_relay.py
tests/test_browser_login_wait.py
tests/test_browser_run_binding.py
```

### Renderer

- 每个 turn 的工具链压缩成一个进度框，默认只显示最新状态，点击后展开时间线详情。
- 隐藏通用“任务已完成”标识；不再机械展示固定的目标、计划、推理摘要和能力匹配。
- 只允许当前 pending approval 操作，历史 approval 只读。
- Explore 生命周期压缩，已经处理/取消的确认不会继续显示可点击按钮。
- 聊天与浏览器默认 50/50，左右内容都使用 `minmax(0, 1fr)` / `min-width: 0` 自适应，展开浏览器时聊天区不再溢出。

主要代码：

```text
app/src/renderer/App.vue
app/src/renderer/components/AgentApprovalCard.vue
app/src/renderer/components/AgentProgressSummary.vue
app/src/renderer/components/AgentThread.vue
app/src/renderer/components/BrowserViewport.vue
app/src/renderer/utils/agentWorkbenchState.js
app/src/renderer/utils/browserWorkspaceState.js
app/src/renderer/views/AgentWorkbench.vue
app/src/renderer/views/BrowserWorkspace.vue
```

### 合并 main

本地 `main@e3382435` 的 v2.2.0/v2.2.1、AI 图像/视频、script favorites、Bailian 示例和发布修复已合入。

冲突解析原则：

- `app/package.json` / lock：保留 Pi agent 依赖，同时升级 `@tabler/icons-vue` 到 main 的 `^3.45.0`。
- `SettingsPage.vue`：保留 agent provider 面板，同时吸收 Bailian upload 配置字段。
- `core/api_server.py`：保留 agent API 的 `Depends` / `StreamingResponse`，同时吸收 `script_favorites`。
- `tests/desktop-backend-startup.test.js`：按合并后的真实主进程契约更新，不回退 browser/runtime 修复。

依赖通过以下命令同步；未执行第三方安装脚本：

```bash
cd app
npm install --package-lock-only --ignore-scripts --legacy-peer-deps
npm install --ignore-scripts --legacy-peer-deps
```

## 4. 自动化验证证据

以下结果均在 merge commit `fc2cfad0` 上重新运行：

```bash
node --test tests/*.test.js
# 986 passed, 0 failed

cd app
npm test
# 801 passed, 0 failed

cd ..
PYTHONPATH=. venv/bin/python -m unittest discover -s tests -p 'test*.py' -q
# Ran 1340 tests, OK, skipped=1

cd app
npm run vite:build
# exit 0, v2.2.1 renderer build

npm run agent-worker:build
# exit 0, dist/agent-worker/index.cjs 729387 bytes

cd ..
node --test integrations/bailianCLI/test/*.test.js
# 13 passed, 0 failed

git diff --check
# exit 0
```

Vite build 只有既有的大 chunk warning，没有构建失败。

## 5. 真实 application-shell 证据

2026-07-19 10:34（Asia/Shanghai）使用合并后代码重启开发 Electron：

- Vite：`127.0.0.1:5174`，PID `89195`
- Electron launcher：PID `47193`
- Electron main：PID `47195`
- Backend：`127.0.0.1:18865`，PID `47266`
- Electron DevTools：`127.0.0.1:9333`
- Electron user-data：`.electron-user-data-agent-browser`
- Backend data root：`.crawshrimp-dev-agent-browser`
- 正式应用端口 `18765` 未触碰。

运行态检查：

- `GET http://127.0.0.1:18865/health?probe=1` 返回 `status=ok`，runtime 为本 worktree、owned backend。
- DevTools target 列表包含 `抓虾 -> http://127.0.0.1:5174/`。
- Computer Use 读取到主窗口标题“抓虾”、版本 `v2.2.1`、智能体导航、会话、输入框和右侧内嵌浏览器区。
- 可见截图确认主窗口不是黑屏，左右区域未越界；主窗口已切到前台并保持运行。

当前启动命令：

```bash
cd /Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace/app
env \
  CRAWSHRIMP_PORT=18865 \
  CRAWSHRIMP_RENDERER_URL=http://127.0.0.1:5174 \
  CRAWSHRIMP_DATA=/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace/.crawshrimp-dev-agent-browser \
  ./node_modules/.bin/electron \
  --remote-debugging-port=9333 \
  --user-data-dir=/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace/.electron-user-data-agent-browser \
  .
```

不要为了排查登录问题删除或重建 `embedded-browser-profile`。本次启动日志出现过一次非致命 `Shared Dictionary/cache` 创建 warning；应用、后端和主窗口均正常启动。如果后续证明它影响真实浏览器，再做只读检查和最小修复。

## 6. P0-P5 当前真实状态

权威矩阵：`docs/superpowers/verification/2026-07-18-crawshrimp-p0-p5-acceptance-matrix.md`。

| Phase | 代码/契约 | 真实应用壳/L2 | 当前结论 |
| --- | --- | --- | --- |
| P0 onboarding | 已实现并全套通过 | one-off、solidify 到安装审批、审批截图已验证；Goal/Plan/Skill/PublicTrace 独立场景仍待补 | 部分真实通过 |
| P1 workspace autonomy | trust/workspace/shell/hooks/rollback 契约已在仓库 | disposable workspace 的 allow/deny/patch/rollback/shell L2 未跑 | Pending live/L2 |
| P2 operations memory | memory/persona/soul 契约已在仓库 | 安全 preference 写入和后续 turn 复用已验证；persona/policy 可审计场景仍待补 | 部分真实通过 |
| P3 schedule/heartbeat | preview/approval/revalidation/heartbeat 契约已在仓库 | 短周期 disposable schedule L2 未跑 | Pending live/L2 |
| P4 composition/recovery | output_ref、分析、blocked continuation 契约已在仓库 | 同 session 导出后分析、阻塞恢复且不重跑导出未跑 | Pending live |
| P5 business agents | catalog/capability profiles 已覆盖多业务族 | Temu/Semir/Shein/monitoring 四类真实对话未全部跑通 | Pending live |

### 已确认的真实 turn

- P0 one-off：`turn-fadcc77f1bf44a12ac9b25652e3dd181`，数据库状态 `completed`。
- P0 solidify：`turn-5de4bfebb3aa4c6488717494e504470f`，生成 `manifest.yaml` 和 `scripts/collect-page-context.js`，走到安装审批后主动取消；数据库状态 `cancelled`。
- 安装审批：`approval-0ad302c1b6a646339d43b5cc8cbf938d`，状态 `cancelled`；当前 pending install approval 数为 `0`，没有安装该草稿。
- P2 memory 写入：`turn-97f16bcc91b54fdfb8c388fc217a8dea`，状态 `completed`。
- P2 memory 复用：`turn-0e02eb37648f4a859341206fa4de8544`，状态 `completed`。

这些状态已在 `.crawshrimp-dev-agent-browser/agent-runtime.db` 只读复查。不要把取消的 solidify turn 写成“adapter 已安装”。

## 7. Temu 登录与真实导出 blocker

Temu 登录仍未完成，也没有真实导出 Excel。

已经确认：

- 站点链路为 `/mms/login -> /auth/obtainCode -> /mms/userInfo`。
- 用户在新页面输入用户名密码并提交后，页面仍提示去 agentseller 主页登录。
- 只读网络复查时，`/mms/userInfo` 返回 HTTP 403，业务 `errorCode=40001`。
- 当时现有 Cookie 均随请求发送，没有发现 SameSite/第三方 Cookie 被浏览器阻断。
- 曾仅在当次页面通过 CDP 临时匹配本机 Chrome UA metadata；该实验没有写入代码，且实验后用户没有再次提交密码。
- 当前代码有 Chromium UA fallback、popup/new-window 管理和人工控制修复，但重启后尚未让用户重新完成一次凭据提交，所以不能宣称登录问题已解决。

安全边界：

- 不读取、记录或输出用户名、密码、Cookie 值、请求体或 token。
- 登录凭据必须由用户在可见页面自行输入。
- 不删除或重建内嵌浏览器 profile。
- 在 `/mms/userInfo` 真正成功且页面业务态可用前，不运行真实 Temu 导出，不声称产出 Excel。

## 8. 下一会话执行顺序

1. 复核 Git、PID、端口、health、Electron 主窗口；不要重复启动 5174/18865/9333。
2. 在现有 Electron 中新开一个最小 Temu 登录验证 turn，确认 popup/跳转可点击；由用户自行提交凭据后只读检查 `/mms/userInfo` 状态和页面业务态。
3. 补 P0 的 Goal/Plan/Skill/PublicTrace application-shell 场景，更新 acceptance matrix。
4. 用独立临时 repo/worktree 跑 P1 allow/deny、patch/diff/checkpoint/rollback、foreground/background shell；不得碰用户真实项目文件。
5. 跑 P2 persona/policy 审计场景，然后用明确审批的短周期 disposable schedule 跑 P3。
6. 准备非敏感样例输出，跑 P4 同 session 分析与 blocked continuation，证明不会重复导出。
7. 依次完成 P5 的 Temu、Semir material、Shein feedback、monitor/report 四类真实对话；每项都写 turn id、审批、output_ref/evidence 和失败边界。
8. 每完成一项就更新 P0-P5 matrix；只有所有 application-shell/L2 门槛都通过后，才向用户报告 P0-P5 全部交付。

## 9. 给下一位 agent 的直接提示

> 继续 `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace` 的 `codex/agent-browser-workspace`。先读 `docs/superpowers/specs/2026-07-16-crawshrimp-ops-agent-platform-design.md`、`docs/superpowers/verification/2026-07-18-crawshrimp-p0-p5-acceptance-matrix.md` 和 `docs/superpowers/verification/2026-07-19-crawshrimp-p0-p5-checkpoint-handoff.md`，再核实 Git/reflog/进程。功能 checkpoint 是 `38169f33`，main `e3382435` 已通过 merge commit `fc2cfad0` 合入。自动化验证为 root Node 986/986、app Node 801/801、Python 1340 OK（skipped=1）、Bailian 13/13，Vite/worker build 均通过。开发服务和 Electron 正在 5174/18865/9333 运行，正式 18765 未触碰。P0 one-off/solidify 到审批、P2 memory 有真实 turn 证据；P1/P3/P4/P5 live/L2 和 Temu 登录/真实 Excel 仍未完成。不要读取凭据/Cookie，不要删除 browser profile，不要误报 solidify 已安装或 Temu 已登录。按第 8 节继续，全部真实场景通过后再交付。
