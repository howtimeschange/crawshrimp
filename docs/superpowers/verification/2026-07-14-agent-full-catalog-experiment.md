# 智能体全仓脚本实验 + 双能力固化

| 项 | 内容 |
|---|---|
| 日期 | 2026-07-14 |
| 分支 | `codex/agent-browser-workspace` |
| L0/L1 自动化入口 | `tests/test_agent_full_catalog_matrix.py` |
| L0/L1 机器报告 | `docs/superpowers/verification/2026-07-14-agent-full-catalog-matrix.json`（测试运行后生成） |
| L2 入口 | `scripts/agent-l2-experience-smoke.py`（显式 opt-in，默认不运行） |
| L2 schema | `docs/superpowers/verification/agent-l2-experience-report.schema.json` |

## 1. 产品双能力（固化目标）

| 能力 | 行为 | 工具 / 资产 |
|---|---|---|
| **A · 脚本编排** | 自然语言 → search → inspect → 参数确认 → run → 内置浏览器投屏 → 结果附件 → 可选分析 | `scripts.*` / `chrome.ensure_open` / `data.*` |
| **B · 探查编写** | 无合适脚本 → skill 指导 + observe/knowledge → 单次结束或 draft→validate→install | 打包 `skills/*` + `author.*`（development_zone） |

系统提示「硬性工具闭环」禁止只 search 静默完成；search 结果 top-N 裁剪；空流标 failed。

## 2. 自动化实验覆盖

```bash
cd /path/to/worktree
PYTHONPATH=. python3 -m pytest tests/test_agent_full_catalog_matrix.py -v --tb=line
```

| 级别 | 内容 | 期望 |
|---|---|---|
| **Capability** | 工具面 + 提示词 + skill 打包 + C3 | 断言恒真 |
| **L0** | 全仓每个 `adapter/task`：search 命中 + inspect 得 `capability_ref` | 100% |
| **L1** | 同上 + 默认/合成 params + scripts.run（FakeRuntimeBridge + allow_once）+ browser_workspace_request | 100% |
| **Gold** | Temu（既有）+ semir-cloud-drive `batch_image_download` 必填参 | 绿 |
| **Analysis** | 注册 result 文件 → list_outputs / summarize | 工具可调用 |
| **Author** | development_zone draft + validate | 工具可调用 |

> L0/L1 报告固定写入 `execution_kind: "fake_runtime"`、Adapter/任务数量、`parameter_fixture_source` 与 `browser_workspace_request_count`。其中 `__agent_matrix__` 只是不缺参时的声明式 schema fixture，**不能**用作真实用户体验或真实站点成功证据。

> L1 **不**登录真实站点；runtime 用 Fake 隔离。真机登录导出仍需人工/E2E。

## 3. 全仓规模（运行时）

由 `list_catalog_task_keys()` / `scan_all` 决定；2026-07-15 全量门禁实测为 **21 adapters / 69 tasks**（含 temu 18、semir-cloud-drive 5）。该数字随已安装目录变化，应以最新 matrix 报告为准。

## 4. 与三条 UX 流程的对应

1. **有脚本执行**：L0+L1 矩阵 + browser expand 事件 + result_files 契约（见 `test_agent_result_files_ux`）。
2. **探查/编写**：skill 打包断言 + author tools；真机 NL 探查仍依赖模型 + Chrome。
3. **数据分析**：data.* 工具接线 + 输出 ref。

## 5. L2：受控本地 Chrome 冒烟

L2 有两个彼此独立的 opt-in：环境变量 `CRAWSHRIMP_AGENT_L2=1` 只允许执行 Gateway/Chrome、search/inspect、只读 frame 和 control lease 预检；缺少 `--execute` 时报告固定为 `blocked / execute_opt_in_required`，不能记为通过。只有操作者进一步明确授权 `--execute`，runner 才会对 allowlist 中每个任务调用 `scripts.run`，并在有界超时内轮询 `scripts.get_run`。

因此，只有在操作者已确认测试账号已经登录、目标任务允许产生其声明的业务效果、参数安全、且同一会话存在可暂停的 Browser Binding 时，才可以运行完整 L2。runner 不会下发浏览器输入事件，也不会把 CDP、文件路径、Profile、Token 或原始服务端响应写进报告。

```bash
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
```

`--task-params-json` 最大 16 KiB，且只能包含 allowlist 中的任务键；执行与终态轮询共享每任务最长 900 秒的有界超时。`CRAWSHRIMP_MAIN_TOKEN` 必须已在本地环境中可用，供 trusted Main-only lease 路径使用；不要把它写入命令历史、报告或聊天。默认报告位于 `docs/superpowers/verification/agent-l2-experience-report.json`，写入前必须通过 Draft 2020-12 schema。

`status: passed` 同时要求：独立 execute opt-in、每个 allowlist 任务确实调用 `scripts.run`、终态成功、至少一个清洗后的 `result_files`，以及 `approval_required`、`browser_workspace`、`result_files` 等必需事件证据。成功状态统一规范为 `terminal_status: completed`；未知状态 fail-closed。其余结果为 `blocked`，并用 `outcome` 区分 `blocked_login`、`blocked_captcha`、`business_failure` 与 `agent_failure`。`blocked_login` 不是脚本失败。租约释放后需要由已有工作流显式确认恢复，因此通过的 L2 会记录 `resume_required: true`。

2026-07-15 的 Task 8 remediation 只使用 fake clients 与 patched transport 验证上述契约，没有连接真实后端、浏览器或业务站点，也没有执行真实 L2。

## 6. 后续真机清单

1. 由操作者确认已认证测试账号、allowlist、全部业务参数与 `--execute` 副作用授权后运行 L2；未确认时保持 L2 不执行。
2. 重启 Electron（新 worker + backend）。
3. 「导出 Temu 近7天商品数据」→ search/inspect/run → 预览展开 → 附件。
4. 无脚本任务 → 探查说明 → 可选固化。
5. 对导出文件「做分析报告」。
