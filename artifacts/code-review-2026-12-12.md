# 抓虾 Crawshrimp 代码审查

2026 年 12 月 12 日　|　桌面版 2.5.19　|　本地 `main` · `4cc6d7a8087474976aaf24cf8240a90d3c59a89b`

**建议先修复 11 项 P1，再发布涉及商品写入、测图、生图和任务机派发的功能。** 离线复现中，天猫用商品 B 的 ID 构造了商品 A 的发布请求，TEMU 将另一款的 SKU 写进重制请求，千牛把旧视频关联到新任务。多条路径在没有拿到回执时会再次发起写入，存在重复提交或重复计费风险。

共 28 项发现，26 项在本地复现，另 2 项来自静态审查。模拟环境能证明代码选择了哪个目标、发出了几次请求、如何保存结果。未在真实平台验证最终写入或扣费，也没有据此认定线上已发生损失。

| 优先级 | 数量 | 处理建议 |
| --- | ---: | --- |
| P1 | 11 | 优先阻断错写、重复提交、错误认领结果和停止后继续领取任务 |
| P2 | 16 | 修复状态不一致、恢复失败、草稿丢失、误报成功和发布中断风险 |
| P3 | 1 | 清理被同名定义覆盖的查询，避免维护时改错实现 |

## 建议修复顺序

| 顺序 | 涉及编号 | 验收目标 |
| --- | --- | --- |
| 1. 固定写入目标，核实结果归属 | 01、03–06 | 表单、SKU 或任务号与本次操作不符就停止。旧任务、旧洗护信息和旧视频均不能作为成功依据 |
| 2. 防止重复写入和重复计费 | 02、07–09、11 | 并发确认只发一次。回执丢失后沿用原请求号查询。部分成功后只处理未完成的款 |
| 3. 让停止操作生效 | 10 | 任务机收到停止信号后不再领取新任务，界面如实展示停止进度 |
| 4. 处理失败与恢复路径 | 12–28 | 按下文的验收条件补充回归，优先处理正在使用的渠道和即将执行的滚动发布 |

[下载离线复现包](code-review-2026-12-12-probes.zip)。压缩包包含脚本、编号对照表和本次输出。脚本断言的是本次观察到的异常行为，**运行通过表示问题已复现**。修复时应按每项验收条件改写断言。

## P1　发布前优先处理

### 01　天猫发布可能写到之前打开的商品

任务与页面 URL 都指向商品 `1065477260163`，但模拟页面模型尚停留在 `999412782684`。模拟接口收到的 `submit.htm` 请求采用了后者。构造请求时页面的 ID 优先，提交前没有检查三者是否一致。

**修复与验收**　从任务固定目标 ID。每次保存或发布前精确比对任务、URL 和加载完成的表单模型。旧模型、缺失 ID、前缀相同的其他 ID 都应产生 0 次写入。

[tmall-packaging-upload.js L5587](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tmall-packaging-upload.js#L5587) [L8152](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tmall-packaging-upload.js#L8152) [L8163](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tmall-packaging-upload.js#L8163)

离线复现　`tmall.mjs`

### 02　天猫发布回执丢失后自动再提交

模拟新版详情页的提交请求发出后连接中断，观察到 1 次 POST 和 1 次发布按钮点击。去掉按钮后，状态机又返回 `submit_final_publish`。第一次请求可能已被平台受理。

**修复与验收**　区分发送前失败与发送后结果未知。后者保留本次商品与内容快照，进入只读核对。丢回执且已受理的样例必须只有 1 次 POST，0 次按钮点击。

[tmall-packaging-upload.js L5749](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tmall-packaging-upload.js#L5749) [L5761](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tmall-packaging-upload.js#L5761) [L5818](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tmall-packaging-upload.js#L5818) [L8183](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tmall-packaging-upload.js#L8183)

离线复现　`tmall.mjs`

### 03　TEMU 按款制唛会切换到同企业码的其他 SKU

按款查得目标 SKU `76096921633` 待制作。按企业码二次查询时，另一款 `50588044853` 是唯一已制作记录。流程选中了后者，进入保存阶段的请求体也指向后者，并开启重制。保存后的回查使用了目标校验，但此处在保存前就已切换目标。

**修复与验收**　从首次选中开始保留 SKU、SKC 和已有标签标识。状态筛选只能在该目标内进行。仅有企业码且跨状态出现多个候选时停止，不能替其他款重制。

[wash-label-create-and-download.js L3512](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/temu/wash-label-create-and-download.js#L3512) [L3625](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/temu/wash-label-create-and-download.js#L3625) [L3642](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/temu/wash-label-create-and-download.js#L3642) [L1771](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/temu/wash-label-create-and-download.js#L1771)

离线复现　`temu.mjs`

### 04　TEMU 重制洗唛会把旧洗护说明当作已更新

模拟重制时将水洗符号从 `5` 改为 `13`，编辑响应丢失，回读仍为 `5`。厂商、日期、批号和尺寸相同即得到 `verifiedByReadback=true`，继续进入导出前的查找阶段。当前核对列表没有覆盖本次实际修改的洗护符号。

**修复与验收**　核对本次提交的全部有业务含义的变更，包括五项洗护符号和成分。关键字段缺失或值仍旧时标为待核对，禁止导出为成功或自动重发。

[wash-label-create-and-download.js L1124](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/temu/wash-label-create-and-download.js#L1124) [L1197](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/temu/wash-label-create-and-download.js#L1197) [L3971](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/temu/wash-label-create-and-download.js#L3971)

离线复现　`temu.mjs`

### 05　千牛把旧视频归给了新生成任务

恢复超时后允许选取提交前已存在的卡片，又单独从页面提取新任务号。模拟新任务 `163470662369` 生成中、旧任务 `163470662368` 已完成，下载指令却将新任务号与旧任务的 `163470662368.mp4` 组合。

**修复与验收**　让任务号、状态和视频 URL 来自同一张已确认的新任务卡。新任务未完成时继续查询该 ID，不能用其他任务的成片兜底。

[qn-img2video-batch.js L1183](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/bala-ai-video-assistant/qn-img2video-batch.js#L1183) [L1559](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/bala-ai-video-assistant/qn-img2video-batch.js#L1559) [L1573](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/bala-ai-video-assistant/qn-img2video-batch.js#L1573) [L1745](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/bala-ai-video-assistant/qn-img2video-batch.js#L1745)

离线复现　`qn.mjs`

### 06　天猫测图超时回查会认领同商品的历史任务

本次需要 3 张图，模拟后台只有旧的在线任务 `OLD`。旧任务只有 1 张无关图甚至 0 张图时，判定都返回成功。在这个样例中，数量筛选只要求 1 张。没有匹配结果时流程又取第一条，最后只看是否在线。

**修复与验收**　记录提交前任务集合，优先按本次实验任务号回查，并核对实际素材身份和完整数量。只有旧任务或结果不完整时保持待核对，不能将这一款标为上线成功。

[run_tmall_ai_image_test_chain.py L4021](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tools/run_tmall_ai_image_test_chain.py#L4021) [L4029](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tools/run_tmall_ai_image_test_chain.py#L4029) [L4041](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tools/run_tmall_ai_image_test_chain.py#L4041) [L4400](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tools/run_tmall_ai_image_test_chain.py#L4400) [L4617](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tools/run_tmall_ai_image_test_chain.py#L4617)

离线复现　`review_workflow.py`

### 07　同一批天猫生图确认可以并发启动两次

让第一次生成停在模拟生图入口，第二次确认同一批次和同一条提示词。两个请求都被接受，生成函数被调用 2 次，使用了 2 个不同的幂等键。`generating` 仍被允许重新初始化，已有 AI 卡片还会被清空。

**修复与验收**　用一次原子更新将批次从待确认改为生成中，持久化运行号和每条提示词的请求键。重复请求返回原进度。用双窗口、响应丢失、部分已出图三组输入验证只创建一次。

[api_server.py L12988](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L12988) [L13006](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L13006) · [run_tmall_ai_image_test_chain.py L1140](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tools/run_tmall_ai_image_test_chain.py#L1140) [L1135](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tools/run_tmall_ai_image_test_chain.py#L1135) [L1304](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tools/run_tmall_ai_image_test_chain.py#L1304)

离线复现　`review_core.py`

### 08　天猫生图在查询超时后会再次创建任务

分别模拟两种情形。第一种已取得远端任务号，轮询始终显示运行中。第二种创建只返回排队状态，未给出查询地址。两种样例都分别以 `same` 和 `same-retry2` 发起了两次创建。在有远端任务号的样例中，失败行也没有保留原任务号。天猫入口没有传入回执回调，因此未走买家秀已有的待查询分支。

**修复与验收**　将受理未知和轮询超时统一记为待核对，保存原任务号或请求键。只有上游明确失败且业务允许再次计费时才创建新单。断言超时只创建 1 次，恢复只查原单。

[api_server.py L6581](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L6581) [L6608](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L6608) · [one_xm_image.py L311](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/one_xm_image.py#L311) [L352](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/one_xm_image.py#L352) [L358](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/one_xm_image.py#L358)

离线复现　`review_core.py`

### 09　云端天猫批次部分成功后，重提会再次包含成功款

A 成功、B 失败后，任务机只上报汇总失败，未保存可供下一次领取使用的逐款成功记录。模拟操作员再次提交，在本地 D1 重新领取到两款素材，Python 生成的两轮计划也都是 `[A, B]`。这里需要人工重提才触发。

**修复与验收**　按批次、款、商品及已审核素材版本记录平台任务号和结果。再次提交排除已确认成功的 A，对结果未知的款先回查。用同机及换机续跑验证只处理 B。

[batch-routes.ts L958](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/batch-routes.ts#L958) [L967](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/batch-routes.ts#L967) · [cloud_job_executors.py L250](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/cloud_job_executors.py#L250) [L517](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/cloud_job_executors.py#L517) [L556](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/cloud_job_executors.py#L556) · [run_tmall_ai_image_test_chain.py L1560](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/tmall-ops-assistant/tools/run_tmall_ai_image_test_chain.py#L1560)

离线复现　`review-d1.inc`、`review_workflow.py`

### 10　任务机显示已停止后仍能领取新任务

让心跳阻塞，在此期间停止任务机。接口等待两秒后返回 `ok=true`、`running=true`，桌面直接提示已停止。心跳恢复后仍调用了领取入口。此时如果有可领取的任务，可能继续执行生图或平台提交。

**修复与验收**　心跳结束后及领取前检查停止信号，休眠改成可被停止信号唤醒的等待。前端区分停止中和已停止。验证停止后新增领取次数为 0，且在途任务有明确处置结果。

[cloud_machine_agent.py L140](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/cloud_machine_agent.py#L140) · [api_server.py L14643](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L14643) [L14906](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L14906) · [SettingsPage.vue L1101](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/renderer/views/SettingsPage.vue#L1101)

离线复现　`review_stop.py`

### 11　桌面批量生图丢失响应后，再点提交会另开一批

前端模拟第一次批量请求丢失响应，界面显示失败并保留原对话框。用相同输入再提交，页面生成了两个不同请求号。SQLite 对照实验中，同号提交两次仅调用一次模拟供应商，换号后累计调用两次。

**修复与验收**　发送前持久化批次请求号和输入摘要。结果不明时先按原号核对或重试，明确另开批次时才更换请求号。覆盖连接断开、窗口重载及有意新建三种路径。

[AiImageWorkbench.vue L2252](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/renderer/views/AiImageWorkbench.vue#L2252) [L2274](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/renderer/views/AiImageWorkbench.vue#L2274) · [api_server.py L12191](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L12191) · [ai_image_service.py L1488](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_image_service.py#L1488) [L1549](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_image_service.py#L1549)

离线复现　`review_desktop.mjs`、`review_state.py`

## P2　失败处理与状态一致性

### 12　任务页用上次成功记录结束了本次排队等待

本项在通用任务页的可排队任务中复现。复用巴拉生图实例，提交返回新排队号，当前运行为空，上一次成功记录的运行号为 7，共 12 条。页面轮询返回了上次的 `done / 7 / 12`，此时新请求仍排在队首。专用视频工作流有独立匹配逻辑。

**修复与验收**　保存排队号，等实时状态或运行历史出现同一排队号后再绑定运行号。回归中即使旧记录已成功，排队未领取也不能显示完成或触发后续同步。

[TaskRunner.vue L2748](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/renderer/views/TaskRunner.vue#L2748) [L2853](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/renderer/views/TaskRunner.vue#L2853) [L2869](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/renderer/views/TaskRunner.vue#L2869) [L2913](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/renderer/views/TaskRunner.vue#L2913) · [api_server.py L327](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L327) · [data_sink.py L2282](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/data_sink.py#L2282)

离线复现　`review_desktop.mjs`

### 13　批量生图校验失败后，空任务一直显示运行中

页面先保存 `running`，后端随后才校验配置并创建批次。模拟提交前配置不可用，任务保留运行中状态，但运行明细为 0 条。后台恢复无记录可处理，删除也被拒绝。

**修复与验收**　先完成输入与配置校验，将运行中状态和首批明细放在同一次写入。提交前失败应恢复草稿或明确失败，验证可编辑、可删除且不影响同任务中其他活动批次。

[AiImageWorkbench.vue L2246](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/renderer/views/AiImageWorkbench.vue#L2246) · [api_server.py L12131](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L12131) · [ai_image_service.py L1498](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_image_service.py#L1498) [L1559](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_image_service.py#L1559) [L1381](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_image_service.py#L1381) [L856](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_image_service.py#L856)

离线复现　`review_state.py`

### 14　重启后视频待提交记录沿用已失效的目录授权

桌面把包含目录和文件授权的待确认请求保存在本地，应用重启后授权密钥会变化。若首次请求落库前中断，重启后沿用旧授权就会失败。本地更换密钥后，用未落库的请求号和旧授权重试，收到 `PATH_CAPABILITY_INVALID`。已落库请求可先按请求号返回，不受该情形影响。

**修复与验收**　先查原请求号。确认没有落库时让用户重新选择路径并继续使用原请求号，避免无效重试循环。分别测试落库前、落库后丢失响应及授权到期。

[main.js L98](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/main.js#L98) · [AiVideoGenerationWorkbench.vue L2424](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/renderer/views/AiVideoGenerationWorkbench.vue#L2424) [L2477](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/renderer/views/AiVideoGenerationWorkbench.vue#L2477) [L2492](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/renderer/views/AiVideoGenerationWorkbench.vue#L2492) · [ai_video_generation_service.py L1938](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_video_generation_service.py#L1938) [L1345](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_video_generation_service.py#L1345)

离线复现　`review_state.py`

### 15　生图参考文件读取失败后仍以缺图请求执行

唯一参考图已不存在，模拟供应商仍收到 1 个不带图片的请求，最终行显示已生成，备注为空。原始读取错误仅写入备注，随后又被成功信息覆盖。商品图任务可能得到与指定商品无关的输出。

**修复与验收**　明确区分纯文本生图和用户已指定参考图的请求。必需输入不可读时在创建前失败，并显示文件名。验证缺失主图、损坏参考图和合法纯文本三条路径。

[api_server.py L6541](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L6541) [L6553](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L6553) [L6581](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L6581) [L6605](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L6605)

离线复现　`review_core.py`

### 16　图片工作台将零张结果记为完成并停止回查

供应商首次返回成功和任务号，图片列表暂为空，下一次查询才会有图。工作台返回成功、完成 1 条、结果 0 张。手动刷新与后台恢复都跳过该条，后续查询为 0 次。

**修复与验收**　有句柄但结果尚未就绪时保留待查询状态，无句柄时明确提示回执异常。验证迟到图片能按原任务号取回，且没有新的创建请求。

[ai_image_service.py L910](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_image_service.py#L910) [L1011](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_image_service.py#L1011) [L1240](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_image_service.py#L1240) [L1381](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/ai_image_service.py#L1381)

离线复现　`review_image.py`

### 17　抓取看板重复点击只返回上次已结束的任务

按页面请求体创建一次抓取，将其置为已成功。随后保持机器选择与统计口径不变，再次发起抓取。第二次返回 HTTP 200 和旧任务号，状态仍为成功，页面却提示已创建。缺省去重键长期只取决于输入。

**修复与验收**　为每次明确的新操作生成请求号，同一次网络重试复用原号。连续双击只入队一次，旧任务结束后的新操作应返回不同任务号并产生新抓取。

[MaterialDataDashboardView.vue L184](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/app/views/MaterialDataDashboardView.vue#L184) · [material-data-routes.ts L278](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/material-data-routes.ts#L278) [L282](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/material-data-routes.ts#L282)

离线复现　`review-d1.inc`

### 18　回收旧租约时可能把持有新租约的机器标为空闲

本地 D1 使用现有的单次尝试配置。第一次回收读到过期任务后暂停，第二次回收完成，用户重提同一任务并领取新租约。恢复第一次回收后，新租约仍有效，机器却从忙碌变成空闲且当前任务号被清除。服务器因此可能允许该机再领单。

**修复与验收**　在同一事务内按任务、机器、旧租约和过期条件完成状态变更及机器释放。旧回收更新 0 行时不得释放。断言新租约仍对应忙碌机器，下一次领取被拒绝。

[machine-routes.ts L204](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/machine-routes.ts#L204) [L542](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/machine-routes.ts#L542) [L573](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/machine-routes.ts#L573) [L1000](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/machine-routes.ts#L1000) · [batch-routes.ts L966](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/batch-routes.ts#L966)

离线复现　`review-d1.inc`

### 19　回收 100 个任务时机器释放语句绑定了 101 个参数

在本地 D1 写入 100 条已耗尽次数的过期任务。统计到释放语句绑定了 100 个任务号和 1 个时间参数。模拟 D1 每条语句 100 个参数的限制后，任务已变成终态，下一次扫描仍残留旧机器占用。未实测线上限额或持续时长，后续心跳可能修正机器状态。

**修复与验收**　优先使用事务内子查询，或按总绑定数分组且支持中断续做。对 99、100、101 条过期任务分别验证任务、机器、事件和关联生成请求一致。

[machine-routes.ts L557](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/machine-routes.ts#L557) [L573](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/machine-routes.ts#L573) [L1000](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/machine-routes.ts#L1000)

离线复现　`review-d1.inc`

### 20　同一个任务机生图请求并发到达会生成两份回执

让同一 `request_nonce` 的两次 `/generate` 都先完成查重，再进入插入。本地 D1 中派发任务只有 1 条，但响应给出两个不同的请求号，生成历史也有 2 条。该问题限于任务机生图接口，复现仅显示回执重复，没有证据表明重复计费。

**修复与验收**　以已落库的任务为准创建或复用唯一关联请求，避免预查询结果决定后续插入。重复请求必须返回同一对任务号和请求号，历史只展示一条。

[batch-routes.ts L579](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/batch-routes.ts#L579) [L617](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/batch-routes.ts#L617) [L622](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/batch-routes.ts#L622) [L1417](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/cloud/approval-workbench/src/worker/batch-routes.ts#L1417)

离线复现　`review-d1.inc`

### 21　定时任务初始化失败后留下互相矛盾的状态

模拟创建运行目录时权限不足。实际回读为计划排队中、实例失败、运行记录运行中、实时状态错误。普通运行已建档，异常发生在统一清理逻辑之前，外层又只对排队和预检保留运行号。

**修复与验收**　从创建运行记录开始统一处理异常，并同时结束运行、实例和计划。注入目录只读、磁盘写满等错误，验证各入口都显示失败原因，且无残留运行中记录。

[api_server.py L8663](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L8663) [L8686](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L8686) [L14097](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L14097) [L14121](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/api_server.py#L14121)

离线复现　`review_schedule.py`

### 22　Shopee 群发预演会清掉客服已有的草稿

在已有未发送草稿的会话选择预演。脚本先写入模板再清空，模拟输入框依次收到模板和空字符串，原文消失，最终却报告预演成功。模拟中没有发送消息。

**修复与验收**　预演优先只读检查。若必须试填，发现非空草稿则跳过，恢复时确认会话及输入内容未被人工修改。验收时原草稿和新输入均应保留。

[bulk-send.js L1247](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/shopee-webchat-bulk-reply/bulk-send.js#L1247) [L1256](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/shopee-webchat-bulk-reply/bulk-send.js#L1256)

离线复现　`shopee.mjs`

### 23　深绘一个文件超时会抹掉同批其他文件的结果

三款在第 399 轮分别为成功、失败和处理中。第 400 轮达到上限后，全部变成处理中，已知失败原因也丢失，运营无法据此选择重试范围。

**修复与验收**　按本次文件 ID 合并状态，只将未终结项目标记为待核对，保留已知成功和失败。要求超时前后前两款状态与错误原因不变。

[upload-to-deepdraw.js L934](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/shenhui-new-arrival/upload-to-deepdraw.js#L934) [L948](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/shenhui-new-arrival/upload-to-deepdraw.js#L948)

离线复现　`deepdraw.mjs`

### 24　Lazada 创建优惠券失败时也能显示成功

模拟提交后跳回同站登录页，或创建页显示 `Creation unsuccessful`。两者都返回成功且错误为空。离开创建页就被视作已创建，失败文案还包含正则匹配的 `success`。

**修复与验收**　先识别登录失效、冲突和错误。成功需有本次活动号或在目标店铺列表匹配本次活动。登录页和否定提示不得计入成功。

[voucher-create.js L1812](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/lazada-plus-v1/voucher-create.js#L1812) [L1816](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/lazada-plus-v1/voucher-create.js#L1816) [L2049](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/adapters/lazada-plus-v1/voucher-create.js#L2049)

离线复现　`lazada.mjs`

### 25　视频 CLI 先创建任务再校验等待参数

百炼和 Seedance 使用 `submit --wait --timeout oops` 时，都先发出 1 次模拟 POST 并收到任务号，随后提示参数无效并以状态码 1 退出。调用方按失败重跑可能产生额外费用。

**修复与验收**　发送前验证所有本地参数。非数字、非正数及无穷值均应 0 次 POST。创建成功后的等待错误要保留任务号，并明确可继续查询。

[bailian.js L44](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/integrations/bailianCLI/bin/bailian.js#L44) [L75](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/integrations/bailianCLI/bin/bailian.js#L75) · [seedance.js L46](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/integrations/seedanceCLI/bin/seedance.js#L46) [L86](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/integrations/seedanceCLI/bin/seedance.js#L86)

离线复现　`cli.mjs`

### 26　随仓浏览器脚本执行器遇到超时会重放整个写入阶段

仓库内 `WebPhaseRunner` 的模拟后端在执行动作后返回超时或页面执行上下文销毁，两种情况下都执行了相同脚本 2 次。此处是独立浏览器脚本入口，桌面核心执行器已有单独的重试控制。

**修复与验收**　默认不重放结果未知的写入。只有调用方明确声明为幂等的只读阶段才允许重试。回归同时覆盖只读恢复及写操作只执行一次。

[phase_runner.py L237](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/skills/crawshrimp-skill/scripts/phase_runner.py#L237) [L301](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/skills/crawshrimp-skill/scripts/phase_runner.py#L301) [L502](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/skills/crawshrimp-skill/scripts/phase_runner.py#L502)

离线复现　`review_workflow.py`

### 27　滚动发布在新包上传前删除旧包

发布 `desktop-latest` 时先删不在新清单内的旧资产，再改标题和上传新包。上传失败或流程被取消时，仍在线的旧更新清单可能引用已删除的文件。此风险限于 GitHub 滚动更新通道，本次未触发发布。

**修复与验收**　先上传并核验带版本号的新包，再替换更新清单，最后按保留策略清理旧包。模拟中途上传失败，旧清单引用的每个文件仍应可下载。

[build-desktop.yml L596](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/.github/workflows/build-desktop.yml#L596) [L600](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/.github/workflows/build-desktop.yml#L600) [L607](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/.github/workflows/build-desktop.yml#L607) [L619](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/.github/workflows/build-desktop.yml#L619)

静态审查

## P3　可维护性

### 28　生图活动任务查询存在两个同名实现

后定义的 `list_active_ai_image_jobs` 会覆盖前面的实现。前者只查顶层状态，后者还扫描嵌套摘要。修复或优化第一个函数不会影响运行结果，容易误判恢复逻辑。

**修复与验收**　保留一个具有明确契约的实现。覆盖顶层已完成但子任务仍在运行和历史记录超过 500 条的恢复场景。

[data_sink.py L784](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/data_sink.py#L784) [L861](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/core/data_sink.py#L861)

静态审查

## 审查与验证范围

本次以本地工作树为基线审查全项目，结合自动化套件、业务路径追踪和故障模拟。人工审查优先覆盖真实写入、付费请求、任务归属、并发与中断恢复。没有逐行审计全部文件，也没有逐项追溯引入版本。本地 `main` 比本地记录的 `origin/main`（`32b99a11`）多一个提交，涉及 85 个文件。尚不能判断其中哪些问题由该提交引入。未访问远端核实最新分支状态。

- 对照了 `app`、`adapters`、`core`、`cloud`、`integrations`、`skills`、`sdk`、`scripts`、`tests` 和 `.github` 中 1,062 个已跟踪文件，测试副本与工作树内容一致。原有历史产物删除和未跟踪文件未纳入评审。
- 对 25 个适配包、100 个业务任务和 SDK 模板的 1 个示例任务执行清单校验，检查加载器、脚本文件及已声明的参数探测脚本。清单均通过。平台行为另以选定场景模拟。
- 使用 Python 3.12.13、Node.js 22.23.1、临时数据目录和本地数据库。平台测试用模拟 DOM 与请求，桌面用例运行从 Vue 文件提取的函数，云端用例通过 Miniflare 加载项目迁移。第 19 项的 101 个绑定参数来自实测，超限报错由测试模拟。
- 未在真实店铺发起写入、发送消息或调用付费生成，未访问生产 D1/R2。未执行完整 Electron 界面操作、Windows 实机测试、安装包签名或 GitHub Actions 发布。

### 项目原有测试

| 范围 | 入口 | 通过 | 其他结果 |
| --- | --- | ---: | --- |
| Python 核心与业务 | `python -m pytest -q -rs tests` | 1,835 | 215 个子测试通过，1 项跳过 |
| 适配器及根目录 JS | `node --test --test-concurrency=4 tests/*.test.js` | 1,412 | 无失败 |
| 桌面端 | `npm --prefix app test` | 558 | 渲染端 `vite:build` 也通过 |
| 云审批工作台 | `npm --prefix cloud/approval-workbench run check` | 276 | 类型检查和 Vite 构建通过 |
| 1XM 代理 | `npm --prefix cloud/one-xm-proxy test` | 11 | 无失败 |
| 百炼 CLI | `npm --prefix integrations/bailianCLI test` | 14 | 无失败 |
| Seedance CLI | `npm --prefix integrations/seedanceCLI test` | 10 | 无失败 |
| 随仓技能 | `python -m pytest -q -rs skills/crawshrimp-skill/tests` | 82 | 18 个子测试通过 |
| **合计** | | **4,198** | **另有 233 个子测试通过，1 项跳过** |

[亚马逊标签样本测试](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/tests/test_amazon_label_splitter.py#L59) 缺少配套 PDF 和 Excel，按测试预设跳过。Python 主套件有 603 条警告，主要与弃用接口有关。桌面和云端的 Vite 构建均提示有压缩后超过 500 kB 的代码块。`git diff --check origin/main HEAD` 通过。

### 离线复现

把[复现包](code-review-2026-12-12-probes.zip)解压到临时目录。在安装好项目依赖的仓库根目录执行以下命令，可按实际位置修改解压目录。脚本会复制当前已跟踪源码，运行结束后删除临时副本。建议在上述基线复现。

```bash
review_dir=$(mktemp -d)
unzip -q artifacts/code-review-2026-12-12-probes.zip -d "$review_dir"
bash "$review_dir/crawshrimp-review-20261212/run.sh"
```

已解压交付包并重新执行，复现结果一致。复现包中的 5 个 D1 用例单独运行，日志中跳过的 21 个是按名称过滤的原有用例，已计入上面的云端全量测试。专项复现不计入 4,198 项。

### 未计入缺陷的更新行为

模拟视频仍在提交时，后端更新检查返回可安装，模拟重启后该视频进入 `UNKNOWN_SUBMIT_RESULT`。桌面安装入口明确启用了 `bypassReadiness`，弹窗会提示操作可能中断，用户确认后才立即重启。基于当前产品交互，将它列为已知行为。

[main.js L2297](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/main.js#L2297) [L2345](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/main.js#L2345) · [updateInstallCoordinator.js L50](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/updateInstallCoordinator.js#L50) [L86](https://github.com/howtimeschange/crawshrimp/blob/4cc6d7a8087474976aaf24cf8240a90d3c59a89b/app/src/updateInstallCoordinator.js#L86)
