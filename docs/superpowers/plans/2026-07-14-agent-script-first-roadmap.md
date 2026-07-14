# 智能体「脚本优先」分阶段执行计划

| 项 | 内容 |
|---|---|
| 文档 ID | `agent-script-first-roadmap` |
| 日期 | 2026-07-14 |
| 分支 | `codex/agent-browser-workspace` |
| 主 Spec | [crawshrimp-agent-runtime-design.md](../specs/2026-07-12-crawshrimp-agent-runtime-design.md) |
| Browser Spec | [crawshrimp-browser-workspace-design.md](../specs/2026-07-12-crawshrimp-browser-workspace-design.md) |
| 状态 | **产品优先级已由用户锁定；P0 完成；全仓 66 tasks L0+L1 矩阵绿；双能力固化 + 三条 UX 主干已落地** |

---

## 0. 用户锁定的产品方向（覆盖此前 UI 误读）

### 0.1 两条正交轴

| 轴 | 含义 | 谁决定 | UI 表现 |
|---|---|---|---|
| **编排策略（模型自主）** | 现有脚本是否够用 → 不够则浏览器探查 → 编写固化 | **大模型 + Runtime 状态机**，不是用户三档模式 | 不暴露「执行/编写」为互斥运行模式；系统提示与 tool 全集支持脚本优先 |
| **审批优先级（用户偏好）** | 确认松紧：能自动过的风险级 / 一律多问一次 / 手动主导 | **用户** | `auto` / `ask` / `manual` 仅调 **Policy 默认审批门槛**，**不裁剪 tool 白名单** |

### 0.2 与主 Spec 的对齐方式

主 Spec §5.2 写了 `auto | 执行 | 编写` 三模式控制 **tool 包**。  
用户现口径更接近：

> **能力全集对模型开放（在安全边界内）**；「先脚本、后探查、再编写」由模型判断；用户只调审批松紧。

实施策略（不推翻 Spec 安全底线）：

1. **默认 tool 集合** = Spec **auto** 档（C1 + C2）：脚本 + 观察/知识；**C3 author 仍默认关闭**，放入本路线图 **P4**。
2. **审批轴** 映射 Policy，而不是 `TOOL_MODES` 裁剪：
   - `auto`：按任务 risk / egress 既有双轴（与 Spec §6.8 一致）
   - `ask`：在 auto 基础上 **收紧**（例如更多 `require_approval`，或对 `remote_mutate` 一律审批）
   - `manual`：最严（几乎所有副作用 tool 先审批；只读可放行）
3. **编写（C3）** 仍遵守 Spec：仅 Adapter 开发区 + 显式开关；排在脚本全量跑通与分析之后。
4. **Browser Workspace** 继续服务「探查/执行可见」；不阻塞 P1 脚本路由，但 P1 验收要能绑定/看到 run。

### 0.3 明确非目标（本路线图前半程）

- 一次启用全部 Pi builtin Provider
- 无确认支付/批量不可逆
- 用 Agent 替代任务中心权威面
- 先做编写流水线或官方 Anthropic 再做 Temu 跑通

---

## 1. 现状基线（审计摘要）

| 能力 | 状态 | 备注 |
|---|---|---|
| C1 `scripts.*` 代码 | 有 | search/inspect/run/get_run/control + capability_ref |
| 全量 adapter 目录 | **20 包 / ~65 tasks**（含 temu 18、semir-cloud-drive 4） | `adapter_loader.scan_all` 应已进入 search 目录 |
| 审批 / prepared intent | 有 | 与脚本 run 绑定 |
| UI 模式 | **错位** | ask/manual 被当成 mode 字符串传到 Gateway，落到「未知 mode → 仅 C1」 |
| data 分析 tools | 有 | 未做业务剧本验收 |
| author C3 | 有实现 | 默认 `development_zone=False`，生产不可见 |
| Provider | 1XM + 自定义 openai_compatible | 设置 UX 偏「当前编辑一个」；多供应商列表/切换不完整 |
| Browser Binding / Screencast | 有 | 与脚本 E2E 联调仍要验收 |

---

## 2. 分阶段路线图（严格顺序）

```text
P0  审批轴纠偏 + 默认 tool 全集（C1+C2）+ 系统提示「脚本优先」   ✅
 ↓
P1  全量脚本可路由：search → inspect → run → 回传
     P1a Temu 金路径（goods_data）                              ✅ 自动化
     UX  内置浏览器展开 + 参数确认卡 + 结果附件                  ✅ 主干
     P1b 森马云盘（semir-cloud-drive）                           ✅ 自动化金路径
     P1c 全库矩阵 L0+L1（Fake runtime，66/66）                  ✅ 见 full-catalog-matrix
 ↓
P2  分析：基于脚本产出 data.* + egress + 聊天报告                 ✅ 编排+产物关联
 ↓
P3  多供应商多模型：配置 N 家 + 前端切换 + Worker 按 ModelRef 注入
 ↓
P4  编写：development_zone + C3 + 打包 skill + observe→draft→install ✅ 默认开启开发区
 ↓
G2  Windows / 公证 / 发布（并行跟踪，不挡 P1）
```

---

## 3. Phase 详情

### P0 — 产品语义纠偏（约 0.5–1 天）

**目标：** ask/manual 只影响审批；不再错误裁剪工具。

| 工作项 | 落点 | 验收 |
|---|---|---|
| P0.1 前端 mode 语义文档化 | `AgentComposer` 文案：审批偏好，非执行模式 | 文案与 tooltip |
| P0.2 Gateway 识别 `auto/ask/manual` | `tool_registry` / `build_tool_specs`：**三档都给 C1+C2**（P4 前不加 C3） | 单测：三 mode tools 集合相同（除 future C3） |
| P0.3 审批优先级 | `AgentPolicy` 或 turn checkpoint：`ask` 收紧、`manual` 最严 | 单测 risk 决策表 |
| P0.4 Worker/系统提示 | 「优先 scripts.search；无命中再 browser.observe；禁止声称已执行而未 run」 | 提示词变更 + 可选单测快照 |
| P0.5 去掉「未知 mode → 仅 C1」陷阱 | 未知 mode 默认 auto 全集 | 单测 |

**Spec 对齐：** 保留 Gateway 权威与 capability_ref；调整的是 UI 误映射，不是放开 shell。

---

### P1 — 全量现有脚本可调用（核心，约 3–7 天）

**目标：** 模型（或测试驱动）能对 **仓库内全部 adapter task** 正确 **搜索 → 选中 → 补参/默认参 → 审批（若需）→ 启动 → 终态/结果回传**。

#### P1.0 目录与路由契约

| 工作项 | 说明 |
|---|---|
| 全量 catalog 金丝雀 | 启动后 `scripts.search ""` 结果数 ≥ 现网 task 总数；与 `scan_all` 一致 |
| 检索质量 | 中文别名/平台名（Temu/森马/云盘）命中；必要时给 adapter 加 search keywords（manifest 扩展或 skill 注入，**慎改 manifest 契约**） |
| inspect 参数 schema | 每个 task 的 params 可被模型/fixtures 填全；缺参 fail-closed 且可读 |
| run 唯一入口 | 禁止绕过 capability_ref；与任务中心同一 runtime bridge |
| 结果回传 | `scripts.get_run` + turn events（status/log tail/output 引用）进会话可见 |

#### P1a Temu 金路径（先跑通再扩）

建议首条（可按你们最常用调整）：

1. `temu` / `goods_data` 或 `goods_traffic_list`（「近 7 天流量/商品数据」类）  
2. 固定 params fixture（登录态依赖：managed Chrome 已登录 Temu）  
3. 验收：  
   - Agent tool 链完整  
   - 任务中心/active run 可见  
   - 终态 completed/failed 有明确事件  
   - （可选）Browser binding 可看投屏  

交付物：

- `tests/` 或 `docs/superpowers/verification/` 下 **Temu agent script E2E** 清单  
- 失败时的诊断：search 未命中 / 参数错 / 审批未决 / Chrome 未就绪 / dispatch 失败  

#### P1b 森马云盘 `semir-cloud-drive`

Tasks：

- `batch_image_download`  
- `tmall_material_match_buy`  
- `tmall_material_new_624`  
- `batch_ai_generate`  

验收同 P1a（至少 1 条主路径全绿，其余 3 条做路由+inspect+dry 或短跑）。

#### P1c 全库矩阵

| 级别 | 内容 |
|---|---|
| L0 路由 | 每个 `adapter_id:task_id` 可被 search 命中 + inspect 成功 |
| L1 启动 | 在「Chrome/登录可用」前提下 run 不因 Agent 层错误失败（业务站失败可计业务失败） |
| L2 深测 | 抽样 + 用户指定高价值任务做完整数据产出 |

脚本：生成 `agent_script_matrix.json`（adapter/task/risk/params_required/last_result）。

**P1 完成定义（DoD）：**

- [ ] L0 对 **全部** task 绿  
- [ ] Temu ≥1 金路径绿  
- [ ] semir-cloud-drive ≥1 金路径绿  
- [ ] 其余 adapter 至少 L0 + 抽样 L1  
- [ ] 审批偏好 ask/manual 不阻断只读 search/inspect  

---

### P2 — 分析（脚本结果之上）

**目标：** 「上次导出里哪些 SKU 差」类问题。

| 工作项 | 说明 |
|---|---|
| 产出关联 | turn/run → `data.list_outputs` 能列出刚跑完的 artifact |
| preview / summarize | egress 策略保持；`ask/manual` 对 business_detail 更严 |
| 提示/Skill | 分析时强制先 list 再 preview，禁止臆造数字 |
| 验收 | Temu 导出后，同会话分析问题引用真实表格字段 |

**Spec 对齐：** C1 data.* + policy egress；不新增无限 tools。

---

### P3 — 多供应商多模型

**目标：** 设置可配置 **多家** Provider；会话级切换 `(provider_id, model_id)`；同一套 tools/审批。

| 工作项 | 说明 |
|---|---|
| 设置 UI | Provider 列表（多行）+ 当前编辑项；非「全局只一个 agent_api_key 槽」错觉 |
| API | list/save/delete/test/refresh 已有则打通前端；缺 list-all UX 补齐 |
| Composer | 已配置且 enabled 的全部 provider×model 可选；标记默认/verified |
| Worker | 按 turn bootstrap 注入选中 provider（已有雏形）；校验 credential 不串用 |
| P0 范围 | 1XM + N 个 openai_compatible 自定义 |
| P1 范围（可后置） | 官方 OpenAI / Anthropic 协议 |

**完成定义：** 至少 2 个已配置 provider，会话切换后 tools 调用与审批仍成立；事件不落 key。

---

### P4 — 编写（C3）

**目标：** 脚本不足时：observe → draft → validate → hash 审批 → copy 安装 → 可手跑。

| 工作项 | 说明 |
|---|---|
| `development_zone` | 配置/设置显式开关（默认关） |
| tool 注册 | zone 开时挂 C3；审批偏好仍作用在 install |
| 流水线 E2E | 与 Browser observe 绑定 |
| 安全 | 维持 copy-only、allow_once、无 link |

---

## 4. 与主 Spec 章节映射

| Spec | 本计划 |
|---|---|
| §1.2 A 执行 | **P0+P1**（主路径） |
| §1.2 A 分析 | **P2** |
| §1.2 B 编写 | **P4**（延后，不砍安全） |
| §1.2 多供应商 | **P3**（P0 子集先做实用，官方家后置） |
| §5.2 模式 | **重解释为审批轴** + 文档修订 PR（见 §6） |
| §6 C1/C2/C3 | P1 用 C1；观察用 C2；C3=P4 |
| §10 G1/G2 | P1 内做集成门槛子集；G2 发布门槛独立 |

---

## 5. 建议的 PR / 提交切片

| 序号 | 标题 | 依赖 |
|---|---|---|
| PR-A | fix(agent): treat auto/ask/manual as approval preference, keep C1+C2 tools | 无 |
| PR-B | feat(agent): script catalog matrix + Temu E2E harness | PR-A |
| PR-C | test(agent): semir-cloud-drive + full L0 matrix | PR-B |
| PR-D | feat(agent): analysis path on script outputs | PR-C |
| PR-E | feat(agent): multi-provider settings and session switcher | PR-A 可并行，建议 P1 后 |
| PR-F | feat(agent): author zone C3 pipeline | PR-C + 产品开 zone |

---

## 6. Spec 文档修订（随 PR-A 提交）

在主 Spec 增加 **勘误/附录**（或 v1.4 补丁段）：

- 产品默认：**审批偏好** `auto|ask|manual`  
- **编排策略**由模型在 C1+C2（+ 可选 C3）内自主选择  
- 原 §5.2「执行/编写」改为：**能力包启用条件**（编写=开发区+开关），不是主 UI 三态  

避免实现与定稿文档长期分叉。

---

## 7. 验证与 Superpowers 用法

| 阶段 | 验证 | 技能/方法 |
|---|---|---|
| 计划 | 本文档 | 对照主 Spec + Browser Spec |
| PR-A/B | unittest + Node + 手动 Temu | SDD / verification 清单写入 `docs/superpowers/verification/` |
| 矩阵 | 生成 JSON 报告 | 可加 `scripts/` 只读 harness |
| 设计变更 | 模式语义 | 可选 `/design` 或 brainstorming skill 出短设计再改 |
| 审查 | clean-room | 既有 review prompt 模式 |

本仓库可用的执行习惯：

- `docs/superpowers/plans/*` 本计划  
- `docs/superpowers/verification/*` 每阶段证据  
- `.superpowers/sdd/*` 任务报告（若团队继续用 SDD）  
- Grok/Claude skills：`design`（大设计）、本地 `brainstorming` / `build-ops-adapter`（adapter 相关时）

---

## 8. 立即执行顺序（下一会话开工清单）

### 第一步（PR-A）— 现在可做
1. `build_tool_specs`：`auto|ask|manual` → 均 C1+C2  
2. Policy：ask/manual 收紧审批  
3. Composer 文案  
4. 系统提示脚本优先  
5. 单测 + 主 Spec 附录补丁  

### 第二步（PR-B）
1. Catalog 计数断言  
2. Temu 固定 task fixture + 尽可能自动化的 agent 层 E2E  
3. 失败诊断文档  

### 第三步（PR-C）
1. semir-cloud-drive  
2. 全库 L0 矩阵  

### 其后
P2 → P3 → P4  

---

## 9. 风险

| 风险 | 缓解 |
|---|---|
| 登录态/Chrome 导致 E2E 不稳 | 分层：L0 无浏览器；L1 需 profile；金路径人工一次登录 |
| search 中文召回差 | keywords / skill 注入 / 同义词表，不先改业务 JS |
| 全库 L1 耗时 | L0 全量 + L1 抽样 + 高价值清单 |
| 审批过严导致「不能跑」 | ask/manual 仍允许 search/inspect；只卡副作用 |
| 多供应商与脚本并行开发抢焦点 | **先 P1 再 P3**（用户已指定） |

---

## 10. Key Decisions

1. **审批轴 ≠ 执行模式** — 用户明确锁定。  
2. **脚本全量可调是 P1 唯一主线** — Temu → 森马云盘 → 全库。  
3. **分析 / 编写 / 多模型严格后置** — 与 §1.2 最终目标一致，但交付顺序按业务价值重排。  
4. **C3 默认仍关** — 符合 Spec 安全；写入 P4。  
5. **Spec 文档用附录对齐产品口径** — 避免再出现 UI「执行/编写」与实现双分叉。  

---

## 11. Open Questions（可选，不挡 P0/P1）

1. Temu 金路径锁定哪一个 task？（默认建议 `goods_data` 或 `goods_traffic_list`）  
2. P1 L1 是否允许「无登录则 skip」还是必须 CI 有 secret profile？  
3. 多供应商 P3 是否必须含 Anthropic，还是 1XM+多自定义即可上线？  

（未回答前：Temu 取 traffic/goods 类；L1 本地可跑、CI 做 L0；P3 先 1XM+多自定义。）
