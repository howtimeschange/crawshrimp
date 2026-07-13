# Agent Browser Workspace 双重全分支审查统一裁决

## 审查范围

- Worktree：`/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
- Branch：`codex/agent-browser-workspace`
- Reviewed HEAD：`b6f1b8ab2a7521c91a35b25db973db6c8d1a848c`
- Base / merge-base：`95d549527891c377f1d82444c1f22d8736021baa`
- Codex 报告：`.superpowers/sdd/codex-full-branch-review-b6f1b8ab.md`
- Grok 报告：`.superpowers/sdd/grok-full-branch-review-b6f1b8ab.md`
- 分域复核：`.superpowers/sdd/triage-package-handoff.md`、`.superpowers/sdd/triage-approval-policy.md`、`.superpowers/sdd/triage-attachment-dto-proxy.md`

## 结论

两轮独立 review 都不是直接执行指令。逐条沿真实调用链复核后，当前分支有 1 个 Critical、8 个需要按 Important 门槛关闭的问题、6 个应随本轮关闭的 Minor，以及 2 个已经明确标注能力边界的可接受残余。当前结论是 `G1 Ready: No`；G2 还另外受真实 Windows、macOS notarization 与发布产物回读阻塞。

## 逐条裁决

| 来源 | Finding | 裁决 | 最终处理 |
|---|---|---|---|
| Grok C1 | packaged Worker 只在 ASAR，Main 却从 `Resources/agent-worker/index.cjs` 启动 | VALID / Critical | 用 `extraResources` 对齐真实运行路径，并从打包产物精确路径执行 self-test |
| Grok I1 | Worker 继承完整 `process.env` 与长效 API/Main token | VALID / Important | 改为跨平台最小环境 allowlist；毒化环境回归不得出现 token/proxy/credential |
| Codex I1 | `open-real-window` 依赖 active Screencast watch | VALID / Important | trusted sender 只做来源校验；Gateway 继续做 binding/target 权威校验；无 pump 也能 handoff |
| Grok I2 | allow 后的晚到 reject 可终止 dispatching/dispatched intent | VALID / Important | reject 仅允许 pending approval + awaiting_approval intent 的同事务 CAS；cancel/interrupt 保留后置终止能力 |
| Grok I3 | session grant 把易变截图 hash 纳入 identity，造成保守误失配 | VALID_WITH_CORRECTION / Important UX | 去掉易变 `evidence_hash`，保留 binding/runtime/target generation；文案改为“本会话允许当前目标同类操作”，不扩大 exact-target 授权 |
| Grok I4 | 未绑定 turn 的 staged attachment 永久留存 | VALID / Important | 新增 session-scoped staged delete、composer remove/clear/unmount 清理与 TTL GC；禁止通用路径删除 |
| Grok I5 | legacy tab DTO 与 `chrome.list_tabs` 泄露 raw CDP target id | VALID_WITH_CORRECTION / Important boundary | Main 为 legacy UI 签发短期 opaque tab ref，并在发送 backend 前解析；Agent tool 只返回 title/url/type |
| Grok I6 | IPv6 loopback proxy 重建时丢失 `[]` | VALID / Important | 统一 bracket IPv6 literal；维持 HTTP、无凭据、loopback-only 规则 |
| Grok M8 | `author.install_adapter` 仅信任模型给出的 `approved_hash` | VALID / Important in development zone | 服务器先静态校验并计算 hash，再发人工 approval；批准后才允许 copy/no-overwrite install |
| Grok M6 | prepared scripts.run 硬编码 risk | VALID_WITH_CORRECTION / Important latent policy | 使用 adapter task 声明风险，缺失仍保守默认为 `remote_mutate/business_detail`；irreversible 禁止 session grant |
| Grok M1 | diagnostic IPC 返回绝对日志路径 | VALID / Minor | 只返回 `{ok:true}` |
| Grok M2 | generic worker event payload 直接进入 Renderer | VALID / Minor | Renderer 边界做逐事件 public shaping + 递归私有字段拒绝；不改变 SQLite 内审计原文 |
| Grok M3 | generic approval issue API 返回 nonce/generation | VALID_WITH_CORRECTION / Minor | 仅收紧 `/agent/approvals` 返回 DTO；存储与 consume 绑定不变 |
| Grok M4 | custom provider 的 `compat.tool_choice_style` 被忽略 | VALID / Minor | payload adapter 按运行时 compat 选择 flat/nested，保留 1XM 行为 |
| Grok M5 | disabled provider 仍可 worker bootstrap | VALID / Minor | turn creation/bootstrap fail closed，不回退到其他 provider |
| Grok M7 | forbidden-tool build gate 是字符串 smoke | ACCEPTED RESIDUAL | 运行时 registry allowlist/denylist 才是权威；文档不把 gate 宣称为语义证明 |
| Grok M9 | Notice gate 是 smoke，不是完整 license audit | ACCEPTED RESIDUAL | 保持准确声明；不伪造完整第三方许可证审计结论 |

## 根因归类

1. 打包门槛验证了“ASAR 中存在文件”，没有验证“Main 实际 spawn 的路径”。
2. Worker 隔离是 bearer token 注入隔离，但子进程环境仍采用父进程全量继承。
3. handoff 把媒体订阅误当成绑定授权；媒体生命周期与 Gateway binding 权威耦合。
4. approval 的 reject、cancel、interrupt 共用过宽的 prepared-state claim 集合。
5. session grant 把审计证据字节哈希误当成稳定业务身份。
6. staged attachment 只有 turn terminal 清理，没有未发送/移除/超时生命周期。
7. 新 BrowserBinding DTO 已收紧，但 legacy tab/UI 与 generic event/approval API 没有统一经过 public DTO 边界。
8. provider 与 author 开发区的边界测试覆盖了常规路径，没有覆盖 IPv6、disabled、custom compat 和真正人工批准。

## 执行规则

- 所有生产代码修改必须先有能复现问题的失败测试，并保留 RED/GREEN 输出到 task report。
- 每个任务由新的实现子代理完成；实现后用独立 reviewer 做 spec + quality 双门槛。
- Critical/Important 以及本轮纳入范围的 Minor 全部关闭后，再跑完整 Python、root Node、Electron App、Vite、Worker、build gates、audit、fresh package runtime-path self-test。
- 最终再次进行 Codex 与 Grok 两轮 clean-room 全分支 review；任何新 Critical/Important 返回统一修复波次，不直接交付。
