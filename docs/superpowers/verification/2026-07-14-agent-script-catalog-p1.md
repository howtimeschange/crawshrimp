# P1 脚本全量路由验收（Temu 金路径）

| 项 | 内容 |
|---|---|
| 日期 | 2026-07-14 |
| 计划 | [2026-07-14-agent-script-first-roadmap.md](../plans/2026-07-14-agent-script-first-roadmap.md) |
| 金路径 | `temu` / `goods_data`，params `{ mode: new, time_range: 近7日 }` |

## 自动化

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_script_catalog -v
```

覆盖：

1. **Catalog canary**：`list_catalog_task_keys()` / 空 query `scripts.search` 与 `scan_all` 全量 task 一致（含 temu.goods_data、semir-cloud-drive.batch_image_download）。
2. **检索**：自然语言「Temu 商品数据 近7日」命中 `temu/goods_data` 且进入 top 结果。
3. **L0 矩阵**：每个 catalog task 均可 empty-search → inspect → 拿到 `capability_ref`。
4. **P1a 金路径**：真实 `scan_all` 中的 Temu adapter → search → inspect → run（审批 allow_once）→ terminal success + get_run；runtime bridge 侧 effect 用 Fake 隔离浏览器登录。

## 人工 / 真机（未在本提交强制）

在 managed Chrome 已登录 Temu 卖家后台时：

1. 智能体会话审批=自动，发送：`导出 Temu 近7天商品数据`。
2. 期望：模型调用 scripts.search/inspect/run；确认卡后任务中心可见 run；可选 Browser 投屏。
3. 失败排查：search 未命中 / 参数 / 审批 / Chrome 未就绪 / dispatch。

## 后续

- P1b：`semir-cloud-drive` 金路径  
- P1c：全库 L1 抽样深测（需登录态）
