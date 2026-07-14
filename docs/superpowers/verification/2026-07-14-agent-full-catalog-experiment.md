# 智能体全仓脚本实验 + 双能力固化

| 项 | 内容 |
|---|---|
| 日期 | 2026-07-14 |
| 分支 | `codex/agent-browser-workspace` |
| 自动化入口 | `tests/test_agent_full_catalog_matrix.py` |
| 机器报告 | `docs/superpowers/verification/2026-07-14-agent-full-catalog-matrix.json`（测试运行后生成） |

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

> L1 **不**登录真实站点；runtime 用 Fake 隔离。真机登录导出仍需人工/E2E。

## 3. 全仓规模（运行时）

由 `list_catalog_task_keys()` / `scan_all` 决定；当前约 **20 adapters / 66 tasks**（含 temu 18、semir-cloud-drive 5）。

## 4. 与三条 UX 流程的对应

1. **有脚本执行**：L0+L1 矩阵 + browser expand 事件 + result_files 契约（见 `test_agent_result_files_ux`）。
2. **探查/编写**：skill 打包断言 + author tools；真机 NL 探查仍依赖模型 + Chrome。
3. **数据分析**：data.* 工具接线 + 输出 ref。

## 5. 后续真机清单

1. 重启 Electron（新 worker + backend）。
2. 「导出 Temu 近7天商品数据」→ search/inspect/run → 预览展开 → 附件。
3. 无脚本任务 → 探查说明 → 可选固化。
4. 对导出文件「做分析报告」。
