# 抓虾智能体：真实 Chrome 内核的可交互浏览器工作台

| 项 | 内容 |
| --- | --- |
| 日期 | 2026-07-14 |
| 分支 | `codex/agent-browser-workspace` |
| 状态 | 已获产品方向确认，待实现计划与 TDD 落地 |
| 覆盖范围 | 覆盖 Browser Workspace v1 中“只读 Screencast / 必须打开真实 Chrome 登录”的产品交互；不取消 Gateway、BrowserBinding 或 CDP 执行边界 |

## 1. 决策

采用 **真实 Chrome 后台执行 + 抓虾内置可交互 Screencast**，而非以 Electron `WebContentsView` 替换电商自动化运行时。

运行脚本的浏览器仍是系统安装的、headed 的 Google Chrome/Chromium，使用抓虾独立持久 profile 和本地 CDP。用户的主界面是抓虾右侧 Browser Workspace：用户能看到页面并通过该视口点击、滚动、输入；Agent/Adapter 仍通过受管 CDP 在同一个绑定 Target 执行。常规任务不得把独立 Chrome 窗口带到前台或要求用户切换过去。

这个决定优先保护现有电商站点兼容性与反爬基线：不改用 Electron WebContents 的嵌入式指纹，不伪造 UA/指纹，也不把日常 Chrome profile 接入抓虾。

## 2. 原因与取舍

### 2.1 为什么不以 WebContentsView 作为主执行器

Electron WebContents 的浏览器指纹、插件/媒体/WebRTC 行为、登录和文件选择器，与完整 Google Chrome 存在差异。站点也可能从嵌入式环境特征、自动化行为节奏、页面注入和账号行为做综合风控。将既有 Adapter 从 CDP Chrome 完全迁移到 WebContents 同时会改变登录态、验证码、下载和脚本运行边界。

本方案保留真实 Chrome 的渲染、网络、Cookie/profile 和页面行为。`9222` 是本机控制通道；目标站通常不能直接观察该端口。它不消除自动化风险，Agent 仍必须遵守现有审批、速率、站点规则与高风险确认策略。

### 2.2 代价

- 输入转发比 `WebContentsView` 难：须处理 CSS 像素映射、DPR、缩放、滚动、键盘、中文输入法和任务切换。
- 原生文件选择器、系统权限、某些验证码或复杂 IME 是不可可靠转发的边界；仅在用户显式选择后切换到真实 Chrome 接管。
- 真实 Chrome 进程仍存在，只是不再作为普通用户流程的可见主窗口。

## 3. 产品流程

### 3.1 已有脚本：检索、确认、执行、附件

1. 用户在 Agent 聊天输入自然语言指令。
2. Agent 先调用 `scripts.search`，命中后 `scripts.inspect`；缺失的表格、日期、筛选条件或配置以确认卡片展示给用户。
3. 用户确认后，Gateway 创建/复用 `browser_binding_id`，为该 run 绑定真实 Chrome Target；`scripts.run` 通过既有 CDP/Adapter 注入执行。
4. 右侧工作台立刻展示该 Binding 的 Screencast。用户可以请求控制权，在不离开抓虾的情况下操作同一页面。
5. Gateway 发布终态和 `result_files`；聊天把受控输出引用渲染成附件，供下载和后续分析。

### 3.2 无脚本：探查、编写、单次或固化

若 `scripts.search` 无可用能力，Agent 转入探查/编写流程：

1. 在开发区显式启用 C3 后，Runtime 提供随应用打包的 `crawshrimp-probe-skill`、`web-automation-skill` 与 `crawshrimp-adapter-skill`，以及项目现有 author capability。
2. Agent 在受管 Binding 上观察网页，生成脚本草案、参数契约和风险说明；用户以自然语言审查。
3. 用户选择“本次任务”：仅执行经审批的临时方案并清理临时产物；或选择“固化为抓虾脚本”：走 validate → hash → 审批 → copy-install，生成可被后续 `scripts.search` 发现的 Adapter task。
4. Runtime 不允许模型绕过 Adapter 安装审批、直接写入任意项目路径，或把探查中的私有 CDP 信息暴露给 Renderer。

### 3.3 数据分析

同一会话的已授权 `result_files` 是 `data.*` 的候选上下文。Agent 在分析前先枚举和预览实际文件，随后按用户要求在聊天输出简短结论、表格解释或分析报告。没有读取到的字段不得臆造；对外发送和业务敏感明细继续使用既有 egress/policy 门槛。

## 4. 交互式 Screencast 架构

```text
Renderer Browser Workspace
  ├─ 显示 Screencast frame
  └─ 仅在持有控制 lease 时发送规范化 input event
                 │ 受信任 preload IPC
                 ▼
Electron Main BrowserInputRelay
  ├─ 校验 sender、binding owner、lease、视口 revision、坐标边界
  ├─ 将 CSS 坐标映射为 Binding Target 坐标
  └─ 通过私有 media bootstrap/CDP 发送 Input.dispatch*
                 │
                 ▼
真实 managed Chrome（独立持久 profile，headed）
                 │
                 ▼
Gateway / SQLite：run、BrowserBinding、审批、事件、result_files 权威
```

### 4.1 控制权

- 显示 Binding、页面标题和焦点，不等于拥有控制权。
- `requestControl(binding_id)` 仅向 Gateway 申请该 run 的短时、可撤销 control lease；批准后任务进入明确的 `waiting_for_user` 或等价状态，Agent 不可与人并发操作同一 Target。
- Relay 只接受 pointer、wheel、keyboard 和安全的 composition 事件；每条事件都携带 lease/binding/viewport revision，过期、错 owner、越界或旧 revision 的事件一律拒绝。
- `releaseControl`、run 终态、Binding invalid/released、窗口销毁和超时都会清理 lease。恢复脚本前向用户显示确认，避免人与 Agent 交替点击。

### 4.2 浏览器可见性与接管兜底

- 普通启动保持真实 Chrome headed，但不抢前台；抓虾右侧是默认且唯一的操作入口。
- 不能可靠通过 Input Relay 完成的场景（系统文件选择器、OS 权限提示、复杂 IME、站点验证码）显示原因和“在真实 Chrome 中接管”按钮。此按钮必须由用户显式点击，且复用同一 Binding/profile。
- 不尝试把日常 Chrome 进程嵌入抓虾，也不共享系统 Default Profile。

### 4.3 安全边界

- Renderer 永不获得 CDP host、WebSocket URL、PID、profile 路径、Target ID 或任意原始 DevTools 命令入口。
- BrowserInputRelay 是 Electron Main 的最小 allowlist；它不提供任意 `Runtime.evaluate`。脚本注入仍只经 Gateway → capability_ref → approved Adapter run。
- `browser_binding_id` 是唯一跨层公开关联键；focus UI 不能改变执行或授权对象。
- 同站点/同 profile 的写操作保持既有互斥策略；多任务只允许已审计的绑定并行。

## 5. 打包与能力发现

发布包必须包含以下项目内技能及其所需静态资源：

- `skills/crawshrimp-probe-skill/`
- `skills/web-automation-skill/`
- `skills/crawshrimp-adapter-skill/`

应用启动时以只读 manifest/catalog 发现它们；技能只在 development zone 与相应 capability/policy 允许时交给 Agent。打包缺失、哈希不匹配或资源逃逸必须 fail closed，并在开发诊断中说明原因。

## 6. 自动化验证策略

### 6.1 TDD 顺序

每项生产实现前先新增一个失败测试并确认失败原因：

1. script-first 决策与缺失参数确认卡；
2. `BrowserInputRelay` sender/lease/binding/revision/坐标校验；
3. 输入事件到 CDP allowlist 的映射及终态清理；
4. Agent 与人工控制互斥及恢复确认；
5. packaged skill catalog 的发现、缺失和 hash/路径拒绝；
6. 单次草案与固化 Adapter 的审批分流；
7. `result_files` 到 data-analysis 上下文和聊天报告引用；
8. 全仓 Adapter task 的 L0/L1 目录矩阵。

### 6.2 测试层级

| 层级 | 证明内容 |
| --- | --- |
| L0 | 全部 Adapter task 可 search、inspect，参数 schema 与 skill catalog 可发现。 |
| L1 | Fake CDP/Runtime 下，确认 → Binding → run → events → result files；输入 lease 不串 Binding。 |
| L2 | 本机真实 Chrome profile 下的抽样站点金路径：用户不离开抓虾即可操作视口；真实登录/业务失败与 Agent 层失败分开报告。 |
| Electron smoke | 受管 Chrome 启动不抢焦点；Screencast + input relay 可用；显式接管才打开真实窗口。 |

全库矩阵对所有脚本运行确定性 L0/L1；真实站点的登录态、验证码和业务数据不伪造为 CI 成功。L2 保留可复现的本机验收记录。

## 7. 完成定义

以下全部成立才可宣称该体验完成：

1. 常规脚本执行不要求用户切换到独立 Chrome 窗口；右侧可见并可在有 lease 时操作同一真实 Target。
2. 已有脚本的确认、执行、监控、结果附件和分析上下文形成闭环。
3. 无脚本任务能在受控开发区使用已打包技能，且单次/固化选择均有审计与审批。
4. 全仓脚本 L0/L1 矩阵通过；受影响 Node/Python/Electron 测试、构建和真实 Chrome L2 抽样均有新鲜验证证据。
5. 任何输入、脚本、任务或结果都不能跨 Binding/session 泄漏；Renderer 不暴露私有 CDP 细节。

## 8. 非目标

- 以 Electron WebContentsView 取代电商自动化 Chrome；
- UA、Canvas、WebGL 或 WebDriver 指纹伪造；
- 无确认的支付、批量不可逆写操作；
- 把用户日常 Chrome Default Profile 接入抓虾；
- 承诺规避站点反爬或验证码。
