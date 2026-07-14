# Agent Browser Workspace 最终双审统一裁决

## 审查范围

- Worktree：`/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
- Branch：`codex/agent-browser-workspace`
- Base：`95d549527891c377f1d82444c1f22d8736021baa`
- Reviewed HEAD：`f6d14c5312cee18d2bb4713c813ab31b6e267053`
- Codex：`.superpowers/sdd/codex-full-branch-review-f6d14c53.md`
- Grok：`.superpowers/sdd/grok-full-branch-review-f6d14c53.md`

## 结论

两份报告均已逐条沿当前代码调用链复核。确认 2 个 Important、2 个 Minor；另由控制器自查确认 1 个附件产品链 Important。Codex 的 `open-real-window` finding 不成立：当前产品只有一个受信 Renderer，Renderer 只提交公开 binding id，Main 使用 main token 调用 Gateway；Gateway 再验证当前 binding、runtime/target generation、暂停 owning run，并在暂停后复验同一 target。此前批准的计划还明确要求真窗口 handoff 不依赖仍存活的 Screencast pump，因此不能重新把媒体订阅当成授权租约。

当前 `G1 Ready: No`，需完成下述统一修复、任务级复审、双重全分支复审和最终全量验证。G2 仍独立受真实 Windows x64 与 macOS notarization/release 证据阻塞。

## 逐条裁决

| 来源 | Finding | 裁决 | 处理 |
| --- | --- | --- | --- |
| Codex I1 | `open-real-window` 未消费 active-watch handoff lease | REJECTED | 与已批准的 no-watch handoff 架构冲突；Gateway exact-binding/generation + owning-run pause 才是权威，单一可信 Renderer 的 binding id 是 action selector，不是跨租户 bearer token |
| Grok I1 | Gateway 启动未调用 active-turn recovery，且遗漏 `awaiting_approval` | VALID / Important | 先恢复 prepared intent，再终结残余 `queued/running/awaiting_approval`，撤销 worker token，并关闭无可恢复 waiter 的 Adapter approval |
| Grok I2 | `agent:start-turn` create/token/spawn 多步流程无补偿 | VALID / Important | 后续步骤失败时 best-effort 中止 Worker，并由 Gateway 幂等 interrupt 已创建 turn；Renderer 不投影失败消息 |
| Grok M1 | start-turn 返回 raw turn、attachment worker ref 与 supervisor diagnostics | VALID / Minor | Main 返回显式 public allowlist，不返回 endpoint、token ref、checkpoint 或 worker diagnostics |
| Grok M2 | 纯附件发送被写成 `start` 且无 user bubble | VALID / Minor | 不再伪造 `start`；纯附件 turn 保留空用户文本，并投影确定性的附件消息摘要 |
| Controller | 已 staging/inspect 的附件没有进入真实 provider messages | VALID / Important | Worker 在 provider 调用前通过 turn-scoped inspect 读取受限内容，生成文本/图片 content blocks；总量有界，仍无通用文件 reader/绝对路径 |

## 绑定边界说明

`open-real-window` 的安全链为：trusted Renderer source check → Main-token route → Gateway current binding/runtime/target generation check → pause exact owning run → re-read and compare exact target → Main-only CDP activation → optional matching watch cleanup。媒体订阅只负责画面生命周期，不承担任务所有权授权。恢复 active-watch lease 会破坏 panel 收起、watch 停止或媒体失败后仍需人工接管的已批准产品行为。

## 修复完成门槛

1. 所有生产改动必须有真实 RED，再做最小 GREEN。
2. 一名新的 Superpowers implementer 处理完整 finding 集合；完成后由新的 task reviewer 同时给出 spec 与 quality verdict。
3. 当前分支重新进行 Codex 与 Grok 两轮独立全分支 review；所有 Critical/Important 必须清零。
4. 全量 Python、Root Node、App、audit、Vite、Worker、自检、build gates、fresh arm64 directory package、packaged Worker self-test 与 strict codesign 全部从最终 HEAD 新跑。
