# 智能体三条 UX 流程 — 实现与验收

| 项 | 内容 |
|---|---|
| 日期 | 2026-07-14 |
| 分支 | `codex/agent-browser-workspace` |
| 范围 | 脚本执行 / 探查编写 / 数据分析 |

## 1. 流程1 · 已有脚本执行

| 步骤 | 行为 | 落点 |
|---|---|---|
| 指令 → 路由 | `scripts_search` → `scripts_inspect` →（缺参先聊天确认）→ `scripts_run` | `tool_harness` 系统提示 |
| 参数确认 | 审批卡展示 adapter/task + `params` 摘要 | `service._public_approval_payload` + `AgentApprovalCard` |
| 内置浏览器 | `scripts.run` 开始即 `browser_workspace_request` 展开右侧预览 | `service._emit_browser_workspace_request` + `AgentWorkbench` |
| 注入执行 | 仍走 managed Chrome + CDP + 任务引擎（非用户手开独立浏览器） | 既有 runtime bridge |
| 结果附件 | 终态收集 `output_files`/artifacts → `result_files` 事件 → 聊天附件卡片 | `DataCapabilities.collect_run_outputs` + UI |
| 打开文件 | `agent:open-result-file` 经 opaque `output_ref` 由 Main 打开 | 不把绝对路径回给 Renderer |

## 2. 流程2 · 探查/编写

| 步骤 | 行为 | 落点 |
|---|---|---|
| 无脚本命中 | 提示进入探查：`chrome_ensure_open` → `browser_observe` / `knowledge_search` | 编排提示 + 打包 skill |
| Skill 打包 | 读取 `skills/crawshrimp-probe-skill`、`web-automation-skill`、`crawshrimp-adapter-skill` | `build_explore_author_skill()` |
| 单次 vs 固化 | 单次：汇报后结束；固化：`author_draft` → `validate` → `install`（审批） | C3 tools |
| 开发区 | 桌面默认 `CRAWSHRIMP_AGENT_DEVELOPMENT_ZONE=1`；`development_zone` 挂 C3，丢弃 `chrome.health` 保持 ≤15 tools | `api_server` + `tool_registry` |

## 3. 流程3 · 数据分析

| 步骤 | 行为 | 落点 |
|---|---|---|
| 产物关联 | `scripts_run` 返回 `result_files` / `output_ref`；也可 `data_list_outputs` | service + data caps |
| 分析 | `data_preview_table` / `data_summarize_output` 作上下文 | egress 策略不变 |
| 输出 | 聊天 Markdown 文案/分析报告（模型生成） | AgentThread MD 渲染 |

## 4. 自动化覆盖

```bash
python -m pytest tests/test_agent_tool_harness.py tests/test_agent_result_files_ux.py \
  tests/test_agent_author_tools.py tests/test_agent_c1_tools.py -q
# app
node --test app/src/agentEventDto.test.js app/src/renderer/utils/agentWorkbenchState.test.js
```

## 5. 真机体验清单（建议）

1. 重启后端 + Electron（worker 需 `npm run agent-worker:build`）。
2. 智能体：「导出 Temu 近 7 日商品数据」→ 应 search/inspect/run；右侧浏览器展开；确认参数后执行。
3. 完成后聊天出现结果文件附件，点击可打开。
4. 同会话：「分析刚才导出的表格」→ data.* + 文案报告。
5. 「帮我探查一个没有脚本的页面并写成适配器」→ 探查说明；选择固化后 draft/validate/install 审批。

## 6. 已知边界

- 「内置浏览器」产品语义 = 应用内 Screencast 预览 + managed Chrome 注入，**不是**把 Chromium 嵌进 Electron WebContents。
- 结果附件依赖任务终态注册的 output path；业务失败或未产出文件时仅提示无附件。
- 关闭编写：环境变量 `CRAWSHRIMP_AGENT_DEVELOPMENT_ZONE=0`。
