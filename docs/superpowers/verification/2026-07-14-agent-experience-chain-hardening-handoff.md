# Agent Experience Chain Hardening 接手报告

**日期：** 2026-07-14

**执行分支：** codex/agent-browser-workspace

**执行工作树：** /Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace

**功能代码基线：** cb32a6aa93e0cd6c97b0a2d24b89ce84d99eab06

**交接时 Git 状态：** 功能代码已全部本地提交；本报告是其后的文档提交。未 push、未合并、未创建 PR。
**对应计划：** docs/superpowers/plans/2026-07-14-agent-experience-chain-hardening.md

## 0. 先读结论

- 计划覆盖的八个实现主题均已落到代码与自动化回归中：参数暂停确认、安全失败、Chrome 输入租约、技能打包、探查/固化决策、结果文件分析、L0/L1 标注和 L2 冒烟入口。
- 真实本地 Chrome 的 L2 验收**尚未运行**。这不是失败：它被设计为必须取得操作者授权后才可运行，当前缺少已认证测试账号、安全目标页/任务和正在运行的 Agent 会话、浏览器 Binding、Electron 窗口上下文。
- L0/L1 全目录测试使用 FakeRuntimeBridge，报告会明确写入 execution_kind: fake_runtime；不能把它表述成真实站点成功。
- 本轮没有 push、merge 或 PR。下一位 agent 不应在未复核当前 HEAD 与用户意图前发布该分支。

## 1. 已完成的计划映射

| 计划主题 | 已交付行为 | 主要提交 |
| --- | --- | --- |
| 1. Worker Gateway 回归夹具 | Worker 事件夹具改为真实的逐 turn Gateway 路由，并覆盖每 turn bearer token。 | 577f26aa、cb32a6aa |
| 2. 安全的终态失败 | 页面未登录/目标未就绪会成为可操作的公开错误，含 target_not_ready 等白名单 reason；不会向聊天泄露路径、CDP、凭据或堆栈。 | ef09294e、1ce7e028 |
| 3. 参数不是自动填充 | 必填参数进入 awaiting_input；用户在 schema 表单中编辑、提交后重新计算指纹并重新审批。原审批不能被编辑后的参数复用。 | eb534b1b |
| 4. Chrome 输入中继 | Renderer 只能经 Main 请求、发送、释放控制租约；Gateway 绑定 owner/session/window，Main 只允许 CDP Input.dispatch 的鼠标、键盘、滚轮、文本事件。 | a4482b42 |
| 5. 三个产品技能打包 | 生产包 Resources/python-scripts/skills 中校验 crawshrimp-probe-skill、web-automation-skill、crawshrimp-adapter-skill 三个根目录。 | a3eff0fb |
| 6. 无匹配脚本后的探查决策 | 结构化探查结果驱动“本次结束”或“固化为抓虾脚本”；固化仍走受限 development_zone 内的 draft → validate → install/审批链。 | bf54feea |
| 7. 结果文件到分析 | 文件卡片带“分析此结果”；Renderer 仅传当前会话的 opaque output_ref，Worker 先 list/preview/summarize，再输出有来源芯片的分析。 | e88dba6e |
| 8. 分层实验 | L0/L1 固定标识为 fake_runtime；新增显式 opt-in、无破坏性的 L2 Chrome 冒烟脚本与结果 schema。 | b1df4add |

## 2. 产品链路与必须保留的边界

### 有现成脚本

自然语言请求会走 scripts.search → scripts.inspect。缺少用户必填值时，流程停在 awaiting_input，Renderer 依据 schema 收集文本、数值、选择、日期和已暂存附件；服务端重新校验并生成新的审批指纹后才允许 scripts.run。

运行时浏览器预览仍是 managed headed Chrome 的 Screencast 投影，不是把用户日常 Chrome 或 WebContentsView 嵌进来。遇到登录/目标页未就绪时，聊天给出公开且可操作的失败信息；不要把内部浏览器元数据塞入错误文本。

### 用户接管浏览器

用户控制路径是 request control → send bounded input → release control。租约有绑定、会话、窗口、超时和 viewport revision 校验；仅允许 CDP Input.dispatchMouseEvent、Input.dispatchKeyEvent、Input.dispatchWheelEvent、Input.insertText。严禁由 Renderer 传入 CDP host、target、WebSocket、任意 CDP 命令或页面 JavaScript。

文件选择器、OS 权限、验证码、复杂输入法和站点阻止等已知不支持情形才可走显式 takeover；takeover 不应变成普通登录流程，也不能终止同一 Binding 的监看。

### 无匹配脚本与脚本固化

no-match/探查结果会形成持久化 review，而不是靠 assistant 自由文本暗示决定。用户选择 one_off 时仅结束本次；选择 solidify 才进入 author.draft_adapter。author.install_adapter 必须仍受 development_zone 和新的安装审批保护。

### 结果文件分析

公开 DTO 与聊天状态只能保存 output_ref、文件名、类型等最小信息。跨会话 ref、裸路径、没有可预览内容的输出、或仍需审批的 egress，均不得产生编造的行级结论。真实路径只允许 trusted Main 通过单独接口用于桌面打开/定位。

## 3. 关键文件地图

| 领域 | 优先阅读的实现文件 |
| --- | --- |
| Gateway、审批、公开错误、探查状态 | core/agent/service.py；core/agent/store.py；core/agent/event_dto.py；core/api_server.py |
| 参数 schema 与 data 输出能力 | core/agent/capabilities/scripts.py；core/agent/capabilities/data.py；core/agent/tool_harness.py |
| Browser Binding / 租约 | core/browser_workspace/service.py；core/browser_workspace/store.py；core/data_sink.py；tests/test_browser_input_relay.py |
| Electron 信任边界 | app/src/main.js；app/src/preload.js；app/src/browserInputRelay.js；app/src/browserInputRelay.test.js |
| Renderer 流程 | app/src/renderer/views/AgentWorkbench.vue；app/src/renderer/views/BrowserWorkspace.vue；app/src/renderer/components/BrowserViewport.vue；app/src/renderer/components/AgentThread.vue；app/src/renderer/components/AgentExploreReviewCard.vue |
| Worker 自动编排 | app/agent-worker/src/runtimeAdapter.mjs；app/agent-worker/src/gatewayClient.mjs；对应 *.test.mjs 与 test/qualityFixes.test.mjs |
| 打包与技能发现 | app/build.yml；app/scripts/after-pack.js；app/scripts/after-pack.test.js；skills/crawshrimp-probe-skill；skills/web-automation-skill；skills/crawshrimp-adapter-skill |
| L2 规范与执行器 | scripts/agent-l2-experience-smoke.py；docs/superpowers/verification/2026-07-14-agent-full-catalog-experiment.md；docs/superpowers/verification/agent-l2-experience-report.schema.json |

## 4. 已记录的验证证据

下列验证在功能代码基线 cb32a6aa 上完成；本报告本身不改变产品源码或测试逻辑。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 全量 Python | ./venv/bin/python -m unittest discover -s tests -p 'test*.py' -q | 916 passed，1 skipped |
| 全量 app Node | cd app && npm test | 454 passed |
| 生产打包 | cd app && npm run build | exit 0，arm64 与 x64 包均构建成功 |
| 打包技能资源 | 检查两个 mac 包的 Resources/python-scripts/skills | 每个包恰有三个声明的产品技能根目录 |

已观察到但不使验证失败的日志：Vite chunk-size 提示、Node module-type 提示，以及 Python 回归里故意触发的权限/错误路径日志。不要把这些误诊为产品失败。

## 5. L2 真实 Chrome 验收：当前状态与运行准则

### 当前状态

**未运行。** 请保持这个结论，直到生成符合 agent-l2-experience-report.schema.json 的真实报告。2026-07-15 remediation 已收紧此契约：环境 opt-in 只允许预检，只有额外显式 `--execute` 才会调用 allowlist 内的 scripts.run；`passed` 还必须具备终态成功、非空 result_files 与必需事件证据。runner 仍不会发送浏览器输入。最新命令与安全边界以 `2026-07-14-agent-full-catalog-experiment.md` 为准。

### 运行前必须取得的授权与上下文

1. 操作者明确确认一个已认证、可安全测试的账号，以及允许产生已声明业务效果的 adapter/task、完整参数和 `--execute` 授权。
2. 活跃的同一 Agent session、browser binding 和 Electron window identity。
3. 本地可信 Main 路径可用；不要把主令牌写入命令历史、报告或聊天。
4. 明确 allowlist，例如 temu/goods_data；不可把宽泛 adapter 或任意页面当成默认目标。

在上述条件被用户确认后，参照实验文档运行（替换尖括号内容，且不要回显令牌）：

    CRAWSHRIMP_AGENT_L2=1 ./venv/bin/python scripts/agent-l2-experience-smoke.py \
      --allow '<adapter/task>' \
      --profile-ready \
      --execute \
      --task-params-json '{"<adapter/task>": {"<required-param>": "<approved-value>"}}' \
      --terminal-timeout-seconds 300 \
      --session-id '<active-agent-session>' \
      --events-turn-id '<existing-ui-turn>' \
      --binding-id '<active-browser-binding>' \
      --window-id '<electron-window-id>'

产物默认写入 docs/superpowers/verification/agent-l2-experience-report.json。status 为 passed 或 blocked；outcome 会区分 passed、blocked_login、blocked_captcha、business_failure、agent_failure。blocked_login 不是脚本失败。成功释放租约后仍需要已有工作流显式恢复，报告会写入 resume_required: true。

## 6. 下一位 agent 的推荐执行顺序

1. 先定位本工作树，执行 git status --short --branch、git rev-parse HEAD、git reflog -5，并检查是否有进程的 cwd 指向该工作树。若 HEAD 正在被其他会话修改，停止写入并向用户报告。
2. 阅读本报告、原计划、全目录实验说明及既有 Browser UX 接手报告；不要仅凭 UI 文案推断安全边界。
3. 如要复跑回归，先运行最贴近变更的 Python/Node 测试，再按需要运行本报告第 4 节的全量套件。测试前后都做 git diff --check。
4. 只有用户给出 L2 三项授权/上下文后才运行 L2。若结果 blocked_login 或 blocked_captcha，记录为环境阻塞，切勿绕过认证、验证码、租约或审批。
5. 若 L2 暴露产品问题，先为该问题添加失败回归，再只修复被证据覆盖的边界；之后重跑目标测试、L0/L1、构建和打包资源检查。
6. 在用户明确要求前，不 push、merge、发布、创建 PR，也不要删除未跟踪的运行时数据。

## 7. 后续审查清单

建议按以下领域逐项审查，而不是只看 UI：

1. **公开数据与安全性：** error/event DTO 是否仍白名单化；output_ref 是否严格同会话；有没有从 Renderer 流入路径、capability_ref、task ID 或 CDP 参数。
2. **审批与参数一致性：** missing required 字段能否绕过 awaiting_input；编辑后是否必然废弃旧审批；附件 ID 是否必须为当前会话暂存项。
3. **Binding/租约并发：** owner/session/window、过期、释放、终态、窗口关闭与 viewport revision 是否一致清理；第二租约能否并存。
4. **Electron IPC：** preload 是否只暴露最小 API；Main 是否验证 sender 并且只转发 allowlisted Input.*。
5. **探索与安装：** one_off 不得有副作用；solidify 是否只能在 development_zone 中进入 author 路线；安装是否始终需要新的审批。
6. **分析可信度：** Worker 是否先读 data 工具证据再写结论；没有预览/跨会话/裸路径时是否拒绝编造。
7. **打包：** 每一架构的 app Resources 中是否只有三个声明技能、Agent Worker 是否可自检，且不把 python-scripts 放进 app.asar。
8. **真实运行：** L0/L1 的 fake_runtime 标签是否保留；L2 是否仍显式 opt-in、无破坏、无秘密输出。

## 8. 可直接给下一位 agent 的接手提示

> 继续 Crawshrimp 的 Agent Experience Chain Hardening。工作树是 /Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace，分支是 codex/agent-browser-workspace。先以 git rev-parse HEAD、git status、reflog 和进程 cwd 核实没有并发修改；功能实现基线为 cb32a6aa，之后只有交接文档提交。先阅读 docs/superpowers/verification/2026-07-14-agent-experience-chain-hardening-handoff.md、原计划和 2026-07-14-agent-full-catalog-experiment.md。八个计划主题都已实现并有完整 Python/Node/build 验证，但真实 L2 Chrome 未运行，绝不能称为真实站点验收。除非用户明确提供已认证安全测试账号、allowlist 目标、活跃 Agent session、browser binding 和 Electron window identity，否则不要运行 L2，更不能绕过登录、验证码、审批或租约。若用户授权 L2，运行非破坏性脚本、保存 schema 合规报告、按 outcome 区分环境阻塞与 Agent 故障。任何修复先写失败回归；未经用户明确要求不要 push、merge 或创建 PR。

## 9. 关联材料

- 原实施计划：docs/superpowers/plans/2026-07-14-agent-experience-chain-hardening.md
- 分层实验与 L2 命令：docs/superpowers/verification/2026-07-14-agent-full-catalog-experiment.md
- L2 报告 schema：docs/superpowers/verification/agent-l2-experience-report.schema.json
- 早期 Browser UX 接手材料：docs/superpowers/verification/2026-07-14-agent-browser-ux-handoff.md
