# 抓虾项目代码审查报告

2026 年 12 月 5 日 · 本地 `main` · `32b99a1179c2` · 桌面版 `2.5.19`

本次审查记录 **33 项发现**，其中 **16 项 P1、14 项 P2、3 项 P3**。建议优先修复平台操作选错对象、审批结果与实际执行不一致，以及 AI 生成重复提交。买家秀离线实测中，上游已经返回任务号，仅后续查询失败，一次操作就发出了 3 个不同幂等键的创建请求。

## 修复顺序

1. **先守住平台实际操作的对象和范围。** 修 Shopee 收件人、TEMU 洗唛回查、深绘上传队列及唯品会换图。天猫提交时原子锁定审批版本，桌面正式执行时绑定本轮预检和输入快照，同时修复定时导出的云同步开关。对应 P1-02 至 P1-09。

2. **把计费提交与结果查询分开。** 先修自动重跑的买家秀，再修生图批次记录、视频重试和云端多图部分成功。验收时同时计数创建请求并读回原任务、已出图片。对应 P1-01、P1-10 至 P1-12、P1-15、P2-02 和 P2-03。

3. **补齐审批、数据与任务恢复。** 给未传素材设置审核前置条件，修复提示词同步覆盖、取消后重报和重启丢队列。使用路径令牌代理的部署应同时处理 P1-16 的内部收据暴露。

P1 优先处理可能导致错发、错改、重复计费、数据丢失或凭据暴露的问题。P2 会中断特定工作流、造成错误结果或影响恢复。P3 影响状态展示、版本说明或测试覆盖。生产发生频率未知。

## 审查与验证范围

按「牛马集群」分派了 4 个只读子代理，分别复核 Python 内核、桌面与发布、云端审批，以及跨平台业务适配器。总控检查接口两端、关键源码和验证输出，并补测买家秀重提、Shopee 身份及发送回读、森马上架表公式、SDK 安装和 StaffDeck 队列状态。

| 范围 | 实际覆盖 |
| --- | --- |
| 后端与桌面 | FastAPI 任务和实例、调度、SQLite、配置、AI 图像与视频、云任务机，以及 Electron 主进程、preload、Vue 任务与工作台、桌面更新和打包流程。 |
| 平台适配器与 SDK | 25 个内置包、100 个声明任务，其中 97 个可见。全部通过当前 Schema 和运行时模型解析，157 个声明的脚本、探测、认证和模板引用均存在。逐段检查了 Shopee、TEMU、深绘、天猫、唯品会、森马、Lazada 等代表性流程的写入与结果回读。 |
| 云端与集成 | 审批台 Vue、Worker、8 份 D1 迁移、R2、审批与任务机交接、Prompt、1XM 代理、百炼与 Seedance CLI、随仓浏览器操作 skill，以及尚未提交的 StaffDeck MCP 和对应测试。 |
| 边界 | 基线为当前工作区，既有历史产物删除及本机配置目录保留原样。在线商家页面、真实账号、供应商计费、生产部署、Windows 安装与跨平台签名升级均未实测。本文中的平台影响根据本地真实代码路径和模拟回执判定。 |

## P1 发现

### P1-01　买家秀查询失败会自动再下生成单

模拟 1XM 每次创建都返回新的远端任务号，随后查询连续返回 502。一次买家秀操作自动发出 3 次创建请求，使用 3 个不同幂等键，累计 9 次查询。SQLite 中 3 条运行记录都没有保留远端任务号。运营无需点击重试便可能产生多笔费用。 [买家秀重试](/Users/xingyicheng/Documents/crawshrimp/core/buyer_show_service.py:552) · [创建幂等键](/Users/xingyicheng/Documents/crawshrimp/core/ai_image_service.py:1629) · [原任务查询](/Users/xingyicheng/Documents/crawshrimp/core/one_xm_image.py:350)

**修复与验收**　创建成功立即保存任务号、查询地址与原幂等键。恢复时以原任务号继续查询，创建回执不明时保留待核对状态。让前三轮查询失败、下一轮成功，断言全程只创建 1 次，重启后仍能取回原图。

### P1-02　Shopee 会把相似买家名当作收件人

目标为 `buyer42`，同店同站搜索结果只有 `buyer420`。离线运行实际匹配函数选中了后者，发送前的会话校验也返回通过。卡片按子串匹配，打开后又把选中卡片的名称当作可接受身份，批量话术可能发给另一位买家。 [卡片匹配](/Users/xingyicheng/Documents/crawshrimp/adapters/shopee-webchat-bulk-reply/bulk-send.js:578) · [发送前身份校验](/Users/xingyicheng/Documents/crawshrimp/adapters/shopee-webchat-bulk-reply/bulk-send.js:753)

**修复与验收**　优先用稳定的会话或买家 ID。仅有用户名时，在明确的用户名字段精确比对，保留平台用于区分账号的标点，并核对店铺与站点。覆盖前缀相同、标点不同、同名跨店和两个候选并列。不能唯一确认身份时，该行不得产生发送动作。

### P1-03　TEMU 洗唛保存后的回查可能切换到另一条 SKU

同一企业码下，刚保存的 SKU A 仍是待制作，SKU B 已制作。用实际脚本和模拟平台回执验证，回查选中 B，后续详情查询改用 B 的身份。若字段不符，流程对 B 设置重新保存标记。 [保存后的回查](/Users/xingyicheng/Documents/crawshrimp/adapters/temu/wash-label-create-and-download.js:4199) · [选中记录的身份](/Users/xingyicheng/Documents/crawshrimp/adapters/temu/wash-label-create-and-download.js:1758) · [重新保存分支](/Users/xingyicheng/Documents/crawshrimp/adapters/temu/wash-label-create-and-download.js:4140)

**修复与验收**　保存前固定目标的商品、SKC、SKU、标签标识。回查须逐项匹配。原目标暂未完成时保留等待或待核对状态。同企业码下 A 待制作、B 已制作时，后续详情、纠正、下载都不能指向 B。待 A 就绪后应继续 A 的流程。

### P1-04　天猫任务机能领到刚被驳回的图

本地 D1 中，提交方读取已批准计划后，另一审核员成功驳回图片。原提交仍返回 201，机器领到的快照写着 `approved`，数据库已经是 `rejected`。本地执行器根据快照选图，可能把已撤销审批的素材提交到天猫。 [生成计划](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts:897) · [写入队列](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts:915) · [任务机选图](/Users/xingyicheng/Documents/crawshrimp/core/cloud_job_executors.py:520)

**修复与验收**　给审批批次增加版本号，将按版本冻结素材清单与创建队列任务放入同一原子写入。版本已变化时，让提交端刷新。交错执行驳回和提交。驳回先成功时旧图不得入队。提交先锁定时驳回须明确失败。

### P1-05　深绘批量上传会启动或清除人工留下的文件

页面队列原有 `AB200.zip`，本次只选择 `AB100.zip`。模拟实际上传阶段时，上传器启动两份文件，本次报告只跟踪 `AB100`。相同条件下执行演练，原有文件和新文件都被移出队列。 [核对队列](/Users/xingyicheng/Documents/crawshrimp/adapters/shenhui-new-arrival/upload-to-deepdraw.js:807) · [启动上传器](/Users/xingyicheng/Documents/crawshrimp/adapters/shenhui-new-arrival/upload-to-deepdraw.js:558) · [清理队列](/Users/xingyicheng/Documents/crawshrimp/adapters/shenhui-new-arrival/upload-to-deepdraw.js:522)

**修复与验收**　记录选择前的队列文件 ID。正式启动前核对队列与本次匹配文件一一对应，存在额外文件便停在确认前。演练清理只移除本次加入的项。保留一份人工待传文件，分别执行演练和正式流程。人工文件必须完整保留，不能被本次启动或计入结果。

### P1-06　唯品会换图可能用另一个颜色的图片通过提审前核验

目标颜色仍保留旧图时，只要新图 URL 出现在同商品另一颜色，回读函数就通过。另一组样例中，同供应商同日上传的旧图处于相同图位，也返回通过。若开启自动提审，流程可凭此结果继续。 [图片比对](/Users/xingyicheng/Documents/crawshrimp/adapters/vipshop-ops-assistant/vipshop-package-main-image-replace.js:4588) · [自动提审分支](/Users/xingyicheng/Documents/crawshrimp/adapters/vipshop-ops-assistant/vipshop-package-main-image-replace.js:5391)

**修复与验收**　将回读限定为本次货号、颜色、用途和图位。平台改写图片地址时，核对可关联的转换 ID 或内容指纹，同时保存预期值和实读值。用同款异色和同日同图位旧图两组样例，应判为未换图并阻止自动提审。另测平台改写 URL 的真实成功条件。

### P1-07　重跑任务实例会拿上一次的 Excel 决定本次能否执行

同一实例历史附件按 ID 升序排列，预检逻辑取首个 `.xlsx`。临时 SQLite 和实际任务组件均验证了两个方向。旧表通过、本次无效时会发起正式执行。旧表失败、本次有效时被拦下。 [选择预检表](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/views/TaskRunner.vue:3117) · [历史附件顺序](/Users/xingyicheng/Documents/crawshrimp/core/data_sink.py:1795) · [附件运行号](/Users/xingyicheng/Documents/crawshrimp/core/api_server.py:6961)

**修复与验收**　保存本次预检的 `run_id`，按附件关联的运行号查找对应的预检结果。找不到唯一匹配时要求重新预检。连续执行两轮，交换两次预检的成败顺序。正式执行始终只由第二轮结果决定。

### P1-08　预检期间换文件，正式执行会改用新文件

真实任务组件配合 Lazada 制券清单，在隔离浏览器中预检 A 时仍能点击选文件。改选 B 后，记录到预检参数是 `A.xlsx`，正式参数是 `B.xlsx`。Lazada 会再做行格式校验，B 中格式合法的券仍可能创建。共 7 个清单任务声明了这一预检模式。 [预检取参](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/views/TaskRunner.vue:3182) · [正式执行取参](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/views/TaskRunner.vue:3200) · [制券行校验](/Users/xingyicheng/Documents/crawshrimp/adapters/lazada-plus-v1/voucher-create.js:1822)

**修复与验收**　预检开始时冻结解析后的行、参数及目标店铺。正式阶段复用这份快照。用户改动关键输入时使原预检失效。用两份各自合法但优惠金额不同的表测试。预检 A 后不得用 A 的结果执行 B，原表被同路径替换也要识别。

### P1-09　新建天猫定时导出时，关闭云同步仍会启用

界面在关闭开关时没有传顶层 `sync_to_cloud`，服务端创建模型默认取真，再把参数写成 `['enabled']`。离线将实际表单负载送入服务端得到这一结果。有云端配置时，执行完成会尝试上传导出表。 [桌面表单](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/views/TaskCenter.vue:390) · [创建默认与归一化](/Users/xingyicheng/Documents/crawshrimp/core/api_server.py:13343) · [上传入口](/Users/xingyicheng/Documents/crawshrimp/core/api_server.py:7464)

**修复与验收**　使新建与编辑共享一个布尔字段和默认值，服务端对用户显式选择只归一化一次。用真实表单分别新建开、关两种计划。读回持久化值，执行关闭的计划时云同步调用次数应为 0。

### P1-10　缓存旧图会覆盖刚提交的生图批次

工作台以整份任务摘要保存缓存路径，并发提交也会更新同一摘要。交错写入时，数据库中运行数从 2 回到 1，新的上游任务号和去重记录随之消失。使用原请求号再提交时，模拟供应商收到第 2 次创建。 [缓存回写](/Users/xingyicheng/Documents/crawshrimp/core/ai_image_service.py:1743) · [内嵌图片分支](/Users/xingyicheng/Documents/crawshrimp/core/ai_image_service.py:1716) · [提交批次](/Users/xingyicheng/Documents/crawshrimp/core/ai_image_service.py:1540)

**修复与验收**　以事务只更新图片缓存字段，或在同一任务锁内重读并合并最新摘要。同时覆盖本地 data URL 与远程图片分支。让旧图缓存和新批次同时写入，断言两个运行、原任务号、缓存路径均保留。重放原请求只返回已有运行。

### P1-11　视频首次提交的本地回执丢失后，重试会另建任务

工作台每次点击创建都会生成新 `requestUid`，后端按该值去重。模拟第一次已保存任务但界面没有收到响应，原样再点击后，两次点击产生 2 个请求号、2 个本地任务。后端可分别启动供应商作业。 [创建按钮](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/views/AiVideoGenerationWorkbench.vue:2441) · [后端去重](/Users/xingyicheng/Documents/crawshrimp/core/ai_video_generation_service.py:1898) · [启动执行](/Users/xingyicheng/Documents/crawshrimp/core/ai_video_generation_service.py:1949)

**修复与验收**　持久保存这次提交意图的标识与输入快照。界面恢复或用户重试时按原标识查回，主动发起下一次生成时再分配新号。丢弃首次成功响应，重新打开界面并重试，最终只有一个供应商作业。用户明确再次生成时可以创建第二个。

### P1-12　视频供应商创建请求遇到 502 后仍允许直接重试

模拟 CLI 在创建时返回网关 502。服务端记录为 `PROVIDER_REJECTED` 且可重试，重试入口随后产生第 2 条运行记录。网关返回错误时，首笔请求仍有可能已被供应商受理。 [CLI 错误分类](/Users/xingyicheng/Documents/crawshrimp/core/ai_video_generation_service.py:863) · [创建异常处理](/Users/xingyicheng/Documents/crawshrimp/core/ai_video_generation_service.py:2643) · [重试门禁](/Users/xingyicheng/Documents/crawshrimp/core/ai_video_generation_service.py:1977)

**修复与验收**　按创建与查询阶段区分错误。将无法判断是否受理的创建错误标为 `UNKNOWN_SUBMIT_RESULT`，保留请求标识并阻止一键重提。有可查任务号时继续查询。分别模拟明确的业务拒绝、创建 502 和查询 502。前者可纠正参数，后两者都不能触发新的创建请求。

### P1-13　云端审批可以批准尚未上传的图片

在本地 D1 已登记素材、R2 尚无对象时，审核页面允许批准。批次变为 `ready_to_submit`，图片读取返回 404，来源任务机随后补传又被拒绝。运营看到一份可提交但缺图的批次。 [审核按钮](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/app/views/BatchReviewView.vue:243) · [审核状态更新](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts:329) · [补传条件](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/asset-routes.ts:274)

**修复与验收**　把上传完成与审核决策分开记录。仅允许审批已落盘、可读取且与登记版本一致的素材，界面对其他素材显示待上传。暂停首张文件上传时尝试审批，然后恢复传输。批准动作只能在文件就绪后成功，任务机随时能补齐尚未上传的对象。

### P1-14　提示词库同步回执会抹掉等待期间的本地编辑

桌面主进程在发出云请求前读取整份本地库，收到回执后原样写回。模拟云回复延迟期间编辑 A、新建 B，同步前状态为新版 A 和 B，回执到达后只剩旧版 A，还被标为已同步。 [同步前快照](/Users/xingyicheng/Documents/crawshrimp/app/src/main.js:1796) · [整库回写](/Users/xingyicheng/Documents/crawshrimp/app/src/main.js:1812)

**修复与验收**　收到回执后重读最新库，只合并本次版本对应的云端 ID 和同步时间。版本已变化时保留本地编辑及待同步标记。延迟 A 的回执，期间编辑 A、新建 B，再返回成功与失败两种结果。A 的新内容与 B 在两种结果下均须存在。

### P1-15　云端 Gemini 多张生成中途失败会丢掉已完成图片

森马或沃卡 Gemini 选择 2–8 张时，Worker 逐张发出请求，直到整组结束才移交结果。本地模拟第一张成功、第二张明确失败，最终整单失败，数据库保存 0 张。重做整组会再次生成已经完成的图片。 [逐张请求](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/one-xm-image.ts:88) · [结果落库时机](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts:721)

**修复与验收**　逐张记录生成状态与返回素材，立即持久化每张已完成图片。聚合任务支持部分完成，并只补失败的序号。让一组的第二张返回 400，第一张应仍可查看和下载。补做时不得再次请求第一张。

### P1-16　带令牌的 1XM 代理地址会随云端批次详情返回

静态核对发现，若部署采用文档支持的路径令牌代理，供应商轮询收据会包含该地址。批次详情序列化整行数据库记录，持有批次读取权限的用户可能接收到代理凭据。仓库默认配置使用直连。部署实际取值和凭据使用情况均未核验。 [批次响应](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts:1372) · [内部收据](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/one-xm-image.ts:338) · [代理地址构造](/Users/xingyicheng/Documents/crawshrimp/cloud/one-xm-proxy/src/index.js:380)

**修复与验收**　用字段白名单构造批次响应，只对前端返回公开状态与素材结果，将原始收据和内部地址留在服务端。给序列化器提供带占位标记的内部收据，断言公开响应的任何层级都没有原始列、代理地址或占位标记。

## P2 发现

| 编号与问题 | 证据与影响 | 修复与验收 |
| --- | --- | --- |
| **P2-01**　云端取消的天猫任务再次提交后无人能领取 | 取消后重报返回 201，队列显示 `queued`，旧取消标记却仍为 1。任务机领取结果为空，审核因存在活动提交返回 409，批次卡住。 [重排队](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts:1335) · [领取过滤](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/machine-routes.ts:387) | 重新入队时原子重置取消、租约及尝试状态，并核对旧作业已终止。验收同一批次完成取消、重报、领取和最终回写。 |
| **P2-02**　视频供应商仍在运行，本地 30 分钟后停止跟踪 | 模拟第 31 分钟供应商仍返回 `running`。本地将它记为 `expired`，恢复扫描不再查询。随后供应商改为成功也无法取回。点击重试会新建一条运行。 [本地过期判断](/Users/xingyicheng/Documents/crawshrimp/core/ai_video_generation_service.py:2754) · [恢复扫描](/Users/xingyicheng/Documents/crawshrimp/core/data_sink.py:1415) | 将本地等待超时记为待查询，保留既有远端号并降低轮询频率。验证同一任务在第 31 分钟后成功，重启也能取回，创建计数仍为 1。 |
| **P2-03**　另一页面查询进度可提前终止仍在执行的云端生图 | 兼容网关同步返回图像，中途没有可查询的任务号。在本地推进时钟超过 5 分钟，另一个页面轮询把尚在工作的请求写成失败。原调用随后返回两张图，最终保存 0 张。 [无句柄的轮询分支](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts:775) · [同步供应商调用](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/one-xm-image.ts:113) | 为仍在执行的工作保留可续租的状态，读进度时避免把正常慢请求直接终结。验证多张总耗时超过 5 分钟、跨页面轮询时能完整接收迟到结果。 |
| **P2-04**　部分素材已审核后，同一批次重同步会中断 | 本地客户端重传全部素材。已驳回素材的元数据同步返回 200，再为相同文件请求上传返回 403。排在后面的未传文件也无法补齐。 [全量重传循环](/Users/xingyicheng/Documents/crawshrimp/core/cloud_batch_sync.py:127) · [上传前置状态](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/asset-routes.ts:275) | 服务端按素材标识与内容哈希返回待传清单，相同内容沿用原对象及审核结果，变更内容显式建新版本。用一张已审核和一张待传素材验证断点续传。 |
| **P2-05**　森马静物核验完成后，公式款色导致整表无法导出 | 正常 Excel 的款色列用公式拼接款号和色号。导入读到了缓存值 `1092601234500321`，回填写入器却用公式文本匹配同一行，报告 1 条无法回填，输出文件未生成。 [按缓存值读取](/Users/xingyicheng/Documents/crawshrimp/core/api_server.py:8090) · [回填匹配](/Users/xingyicheng/Documents/crawshrimp/core/semir_launch_packaging.py:161) | 以工作表和原始行号关联核验结果，或用只读值工作簿做匹配、用保留公式的工作簿写回。验证公式款色和公式日期的多行表，公式及格式应保留，四个核验列写到正确行。 |
| **P2-06**　Shopee 将输入框清空或历史话术误报为本次发送成功 | 模拟发送后的页面始终没有新增消息。输入框清空时报告成功。输入框仍有草稿，但历史区有同样话术时也报告成功。运营结果表无法区分本次是否送达。 [历史文本查找](/Users/xingyicheng/Documents/crawshrimp/adapters/shopee-webchat-bulk-reply/bulk-send.js:719) · [发送结果判定](/Users/xingyicheng/Documents/crawshrimp/adapters/shopee-webchat-bulk-reply/bulk-send.js:1383) | 点击前记录会话最新消息标识，点击后核对新出现的我方消息及发送状态。证据不足时保留待核对，并避免自动重发。验收上述两例及真实新增消息的对照。 |
| **P2-07**　巴拉视频已排队的任务在后端重启后消失 | 千牛批量视频、AI 换装允许排队。实例先持久化为 `running`，排队请求只存在内存。模拟重启后，队列从 1 变为 0，首次排队的实例仍显示运行中且没有 `last_run_id`，启动恢复处理 0 行。 [内存排队](/Users/xingyicheng/Documents/crawshrimp/core/api_server.py:351) · [实例预先标记](/Users/xingyicheng/Documents/crawshrimp/core/api_server.py:13996) · [启动恢复条件](/Users/xingyicheng/Documents/crawshrimp/core/data_sink.py:2315) | 返回排队成功前持久化请求、顺序及 `queued` 状态。重启只恢复尚未开始的项，为已经对外提交的项保留回查入口。验收重启前后的同一队列标识、顺序和实例状态。 |
| **P2-08**　安装包里一条错误 cron 会阻断其他定时任务 | 离线安装一个少写一栏的 cron 规则，接口返回 400，但包已经落盘。下次启动时，同一个异常跳过全局调度器启动，其他正常计划一并停摆。 [安装后注册](/Users/xingyicheng/Documents/crawshrimp/core/api_server.py:12904) · [解析 cron](/Users/xingyicheng/Documents/crawshrimp/core/scheduler.py:150) · [启动异常边界](/Users/xingyicheng/Documents/crawshrimp/core/api_server.py:9893) | 安装生效前验证每条定时规则，失败保留上一有效版本。启动时隔离异常任务并显示错误。验证错误包与既有正常计划并存时，正常计划仍可触发。 |
| **P2-09**　配置并发保存会丢更新，中断写入会破坏整个配置文件 | 两个调用分别修改不同配置且均返回成功，交错写入后机器开关恢复为旧值。模拟写入中断留下 0 字节文件，下一次读取抛出 `JSONDecodeError`。收藏功能也会写整份配置。 [配置写入](/Users/xingyicheng/Documents/crawshrimp/core/config.py:145) · [配置合并](/Users/xingyicheng/Documents/crawshrimp/core/config.py:150) · [收藏入口](/Users/xingyicheng/Documents/crawshrimp/core/script_favorites.py:31) | 将所有写入口统一到覆盖完整读改写的锁，先写同目录临时文件再原子替换。验收并发更新保留双方字段，写盘失败后旧文件仍可解析。 |
| **P2-10**　本地提示词保存失败后仍会上传旧版 | 保存函数捕获磁盘错误后正常返回，调用方继续执行云同步。模拟本地写入失败，旧库仍送往云端，界面显示同步成功。 [保存异常](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/views/LocalPromptLibrary.vue:432) · [后续同步](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/views/LocalPromptLibrary.vue:445) | 让保存操作返回明确的失败结果，阻断后续上传并保留草稿。模拟磁盘写失败，验证云调用为 0，页面仍显示待保存内容。 |
| **P2-11**　云端提示词列表显示已保存，删除的行会回来 | 页面删除一行后只发送剩余行，Worker 逐项新增或更新。本地从 A、B 删去 B 并保存，接口返回 200，刷新后仍有 A、B。删除最后一行还会被当作空提交。 [页面删除](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/app/views/PromptLibraryView.vue:289) · [服务端批量更新](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/prompt-routes.ts:269) | 显式传递被删除项 ID，并与保留行的更新一起提交，按版本保存历史。验收删除中间行和最后一行，刷新及重新打开后的结果应一致。 |
| **P2-12**　云端提示词批量导入、保存出错时会留下半成品 | 两行模板的第二行缺少 Prompt，导入返回 400，本地 D1 已经新增一个库和第一行。原样重试可再建一个库。既有库的批量保存也逐行校验写入，后行失败时前行已经生效。 [导入建库](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/prompt-routes.ts:199) · [逐行校验与写入](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/prompt-routes.ts:273) | 先验证整批数据，再在同一事务内写库和模板。验收后行无效时零变更，修正后重试只产生一份完整结果。 |
| **P2-13**　天猫提交成功后，模板通过率反而从 100% 变为 0% | 仪表盘将所有生成图都计入分母，分子仅接受当前状态 `approved`。一张已批准图片提交后变为 `submitted`，同一模板的通过率随即跌至 0%。 [通过数与通过率计算](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/dashboard-routes.ts:73) | 由审核事件计算通过数，或将已提交的通过图片计入分子。确认产品指标口径，再以待审、已批准、已驳回、已提交四种状态验收。 |
| **P2-14**　SDK 文档允许的多条件表单无法安装 | 在 SDK 模板的 `visible_when` 中按文档写入两条规则。JSON Schema 校验通过，安装器使用的 Pydantic 模型拒绝数组并报 `dict_type`，适配包无法加载。现有 25 个内置包均能加载。 [SDK 示例](/Users/xingyicheng/Documents/crawshrimp/sdk/ADAPTER_GUIDE.md:1286) · [Schema](/Users/xingyicheng/Documents/crawshrimp/sdk/manifest.schema.json:111) · [运行时类型](/Users/xingyicheng/Documents/crawshrimp/core/models.py:113) | 对齐模型、Schema 与渲染器的规则类型。将文档中的单条及多条规则分别通过安装入口和表单渲染验收。 |

## P3 发现

| 编号与问题 | 证据与影响 | 修复与验收 |
| --- | --- | --- |
| **P3-01**　更新弹窗的标题与说明可能来自两个不同版本 | 模拟 R2 已更新至 2.5.19、GitHub Latest 仍为 2.5.18。桌面取首个成功响应，弹窗出现 2.5.19 的标题和 2.5.18 的正文。正式发布的两个来源存在先后顺序。 [说明取源](/Users/xingyicheng/Documents/crawshrimp/app/src/updateService.js:286) · [显示正文](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/components/UpdateChangelogModal.vue:62) | 按待下载版本获取并校验标签，源返回旧版时继续查下一来源。用两个镜像短时不同步的场景验收。 |
| **P3-02**　工作区内的 StaffDeck MCP 把排队回执写成已启动 | 尚未提交的 StaffDeck 集成对真实排队响应 `{status: "queued"}` 统一包装成 `mode: "started"`。离线样例中，队列位置为 1，顶层状态却已表示开始，调用方可能提前进入下一步。 [MCP 状态映射](/Users/xingyicheng/Documents/crawshrimp/integrations/staffdeck-mcp/staffdeck_mcp/server.py:198) · [后端排队回执](/Users/xingyicheng/Documents/crawshrimp/core/api_server.py:355) | 将 `queued` 纳入工具输出协议并保留队列请求号。后台已启动才返回 `started`。分别以即时启动和队列响应验收。 |
| **P3-03**　默认 CI 会漏掉已有的桌面与云端回归 | 桌面默认测试 glob 不匹配图片结果溯源的 `.test.mjs` 文件，单独执行有 9 项。仓库内的 GitHub Actions 测试任务也未调用审批台和代理测试，两者本次本地共运行 266 项。 [桌面测试命令](/Users/xingyicheng/Documents/crawshrimp/app/package.json:16) · [CI 测试任务](/Users/xingyicheng/Documents/crawshrimp/.github/workflows/build-desktop.yml:105) | 调整测试发现规则，把云端类型检查与两个云项目的离线套件接到对应变更的 CI。验收 CI 清单能发现这 9 项，并能单独阻断云端回归。 |

## 验证记录

**4,130 项随仓测试通过，1 项跳过。** 另有 217 个 Python 子测试通过。下表按测试文件归属去重，针对审查发现临时编写的验证不计入通过总数。

| 套件或检查 | 本次结果 |
| --- | --- |
| Python 后端与业务 `pytest tests`，含工作区中的 StaffDeck 用例 | 1,808 通过，1 跳过，另有 199 个子测试通过 |
| 根目录 Adapter 与跨层 JavaScript 契约测试 | 1,403 通过 |
| Electron、renderer、更新与打包脚本默认测试 | 538 通过，含显式指定 Python 运行时后的图片和 PDF 解码用例 |
| 桌面默认命令遗漏的图片溯源测试 | 9 通过 |
| 云端审批台 Vitest / 1XM 代理 Node 测试 | 255 / 11 通过 |
| 百炼与 Seedance CLI | 合计 24 通过 |
| 随仓浏览器操作 skill | 82 通过，另有 18 个子测试通过 |
| 构建及静态检查 | 两端 Vite 构建、云端 TypeScript 类型检查和深绘 Manifest 验收入口全部通过 |

测试使用当前源码的临时副本、已有依赖、Node 22.23.1 和 Python 3.12.13。Python 的下载目录指向临时目录，Electron 更新下载测试连接本地测试服务器。Amazon 标签样本用例依赖个人下载目录中的专用 PDF 和 Excel，本次环境跳过该项。两个 Vite 构建都给出了大于 500 kB 的分块提示。

额外验证包括临时 SQLite、实际 Vue 组件与隔离浏览器、适配器 Node VM、模拟供应商以及本地 Miniflare 的 D1/R2。云端 9 条附加用例覆盖取消后重报、审批与入队竞争、未上传素材审批、部分同步、两种多图失败、两种提示词编辑错误和模板通过率。P1-16 的部署前提仅做静态核对。
