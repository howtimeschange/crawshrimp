# Crawshrimp 代码审查修复与复测报告

2026 年 12 月 5 日 · 本地 `main` · 桌面版 2.5.19 · 基线 `32b99a1179c2194e74400d9b5b0d2c82cf3bc7ca`

**初审的 33 项问题已在本地修复并通过独立复审，包括 16 项 P1、14 项 P2、3 项 P3。最终全量通过 4,198 项，失败 0 项，跳过 1 项，另有 233 个 Python 子测试通过。**

牛马集群按 AI、平台适配器、桌面、云审批和提示词分派修复子代理，云端恢复另设专项。每组修复由未参与其实现的审查者复核。总控整合内核、定时任务、配置与 CI，并验证最终工作树。独立复审沿用原来的失败样例，另测旧版本升级、并发写入、回执丢失和服务中断。下表的供应商请求与平台写入次数来自离线模拟。 [原始审查报告](/Users/xingyicheng/Documents/crawshrimp/artifacts/code-review-2026-12-05.md)

## 独立复审记录

| 场景 | 原反例在修复后的结果 |
| --- | --- |
| 买家秀升级续跑 | 从旧版代码生成数据库。旧版对同一行发出 3 次创建、9 次查询，仅留下 `Bad Gateway`。升级后同一任务为「待核对」，新增创建和查询均为 0。旧库仍有远端号时，仅查询原地址一次并取回图片。 |
| 图片与视频恢复 | HTTP 图片和 data URL 在不同进程与新批次同时写入，缓存和两个批次均保留。旧视频创建遇 502 时不能直接重试。已经删除或被新运行替代的视频不会被恢复。 |
| 平台写入 | Shopee 仅正确会话及新增我方消息可以确认成功。TEMU 洗唛丢失保存回执时只回查原 SKU。深绘混合队列启动次数为 0。唯品会仅在目标颜色和图位的图片身份得到确认后提审。 |
| 七个任务的预检 | 同一实例新旧表给出相反结论时只认当次结果。用真实 Chrome、CDP、制券预检脚本和临时 Excel 测试，SG 有身份但目标 TH 没有身份，或 TH 票据发生变化时，正式入口均为 0 次。仅未选择的 MY 会话变化时正式入口为 1 次。 |
| 配置与任务恢复 | 10 个进程的配置更新全部保留。排队请求的领取、实例状态和原请求号可跨重启核对，已经开工的请求不会自动再次派发。 |
| 云端素材与慢任务 | 已审核素材丢失 R2 对象、D1 索引写入中断均可由来源任务机恢复。四次慢失败合计 956 秒，第五张仍可生成并下载。旧执行器过期后才返回的图片也能收回，两个序号合计调用两次。 |
| 旧素材版本 | 对没有 ETag 但登记了 SHA-256 的旧行，核对 R2 实际字节。内容不符时详情显示待传、审批返回 409。补传后的第 2 版重新审核，保留第 1 版字节与审核历史。同内容旧文件仍是第 1 版，首次回读的修订号可以直接入队。 |

## P1 修复明细

| 编号 | 场景 | 修复 | 验收证据 |
| --- | --- | --- | --- |
| P1-01 | 买家秀续跑与重复计费 | 创建前记录提交意图，受理后持久化远端号。查询失败或返回空图时回查原单。旧版仅剩错误正文、无法确认是否受理时保留原任务待核对。 [实现](/Users/xingyicheng/Documents/crawshrimp/core/ai_image_service.py) | 已受理后查询失败、迟到图片、重启、旧库带号和无号均覆盖。旧库缺号且只存 `Bad Gateway` 时新增创建 0 次。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_buyer_show_service.py) |
| P1-02 | Shopee 收件人 | 按买家、店铺和站点唯一匹配，优先校验稳定标识，打开会话后再核对身份。 [实现](/Users/xingyicheng/Documents/crawshrimp/adapters/shopee-webchat-bulk-reply/bulk-send.js) | 相似名、标点差异、异店、异站和重复卡片均停在发送前，唯一匹配可继续。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/shopee-webchat-bulk-reply.test.js) |
| P1-03 | TEMU 洗唛回查 | 保存时固定商品、SKC、SKU 和可得的标签标识。保存响应丢失后只查询原记录。 [实现](/Users/xingyicheng/Documents/crawshrimp/adapters/temu/wash-label-create-and-download.js) | 同企业码下 B 已制作、目标 A 尚未就绪时不会转到 B。模拟响应丢失后已保存与尚不可确认两条路径均无第二次保存。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/temu-wash-label-create-and-download.test.js) |
| P1-04 | 天猫审核与入队竞争 | 按审核修订号和提交状态对候选素材进行原子检查，领取使用已确认的快照。 [实现](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts) | 先驳回时旧快照不能入队，先入队时冲突驳回返回 409。 [回归](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/tests/review-recovery-d1.test.ts) |
| P1-05 | 深绘人工上传队列 | 记录本次加入的文件 ID，启动前重新核对集合，演练只移除本次加入的文件。 [实现](/Users/xingyicheng/Documents/crawshrimp/adapters/shenhui-new-arrival/upload-to-deepdraw.js) | 人工文件在演练和正式执行中均保留，校验后插入其他文件也会阻止启动。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/shenhui-new-arrival-upload-to-deepdraw.test.js) |
| P1-06 | 唯品会换图提审 | 先保存草稿，按货号、颜色、图片用途和图位回读，再用图片标识或内容摘要确认新图。 [实现](/Users/xingyicheng/Documents/crawshrimp/adapters/vipshop-ops-assistant/vipshop-package-main-image-replace.js) | 同款异色、同日旧图均阻止提审，允许可确认的 CDN 地址改写。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/vipshop-ops-assistant-package-main-image-replace.test.js) |
| P1-07 | 重跑实例误读历史预检表 | 预检回执和附件绑定本次实例及运行号，必须恰好匹配一份结果。 [实现](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/views/TaskRunner.vue) | 旧成功新失败、旧失败新成功、缺失和重复附件均由本轮结果决定。 [回归](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/taskRunnerPrecheck.test.mjs) |
| P1-08 | 预检后输入、店铺或会话变化 | 冻结参数及解析后的工作簿，保存文件摘要、标签页与文档身份。正式执行前核对同一上下文。 [实现](/Users/xingyicheng/Documents/crawshrimp/core/api_server.py) | 7 个清单走分阶段运行。换表、换文档或登录失效均阻断。Lazada 另测 SG 已登录但实际 TH 身份缺失、TH 票据切换及单站成功。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_task_precheck_run.py) |
| P1-09 | 定时导出云同步开关 | 桌面创建与编辑发送同一顶层布尔值，服务端按选择保存。 [实现](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/views/TaskCenter.vue) | 执行关闭、开启、再关闭的计划，导出成功，对应云同步调用为 0、1、0。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_task_schedules_api.py) |
| P1-10 | 生图缓存覆盖并发批次 | 缓存路径只更新 SQLite 对应键。批次写摘要时在同一事务读取最新缓存。 [实现](/Users/xingyicheng/Documents/crawshrimp/core/data_sink.py) | 跨进程交错写 HTTP 图片和内嵌图片，两批运行、缓存与去重索引均保留，重放新增创建 0 次。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_ai_image_workbench_batch.py) |
| P1-11 | 视频首次创建回执丢失 | 桌面持久化待确认请求号和输入，恢复后沿用原请求号。 [实现](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/views/AiVideoGenerationWorkbench.vue) | 丢弃第一次响应并重开页面，同一意图只有一个作业，用户确认新一轮后才得到第二个请求号。 [回归](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/utils/aiVideoGenerationWorkbench.test.js) |
| P1-12 | 视频网关错误重复提交 | 区分创建回执未知和明确拒绝，统一约束编辑、重试及历史运行的展示。 [实现](/Users/xingyicheng/Documents/crawshrimp/core/ai_video_generation_service.py) | 新旧 502 样例均禁止重提。明确 400 参数错误可修正。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_ai_video_generation_service.py) |
| P1-13 | 上传前误审批 | 批次详情和审核检查对象及已登记的 ETag。遗失对象可由原任务机按原内容恢复。 [实现](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/asset-routes.ts) | 缺少对象时阻止审批，旧行的已登记哈希与实际内容不符时返回 409。补传同一内容恢复原审批，变更版本重新待审。 [回归](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/tests/review-recovery-d1.test.ts) |
| P1-14 | 提示词同步覆盖本地编辑 | 回执落地时重读最新库，按本次上传版本合并云端标识和状态。 [实现](/Users/xingyicheng/Documents/crawshrimp/app/src/main.js) | 延迟成功和失败回执，期间编辑 A、新增 B，新内容和待同步状态保留。 [回归](/Users/xingyicheng/Documents/crawshrimp/app/src/localPromptLibrarySync.test.js) |
| P1-15 | 云端多图部分失败 | 每个序号独立持久化状态与素材，保留部分结果，补做只领取可重试的序号。 [实现](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts) | 二张中的第二张明确失败时第一张可下载。补做后模拟供应商总共收到三次调用。 [回归](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/tests/review-recovery-d1.test.ts) |
| P1-16 | 批次详情暴露内部回执 | 生成记录通过公开字段白名单返回，供应商收据与内部轮询地址保留在服务端。 [实现](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts) | 以无效占位值检查序列化后的完整响应，未出现内部字段和占位地址。 [回归](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/tests/review-recovery-d1.test.ts) |

## P2 修复明细

| 编号 | 场景 | 修复 | 验收证据 |
| --- | --- | --- | --- |
| P2-01 | 天猫取消后无法重报 | 原任务终止后才能重新入队，同时重置取消标记、尝试状态及租约。 [实现](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts) | 在同一批次完成取消、重报、新租约领取和最终回写。 [回归](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/tests/review-recovery-d1.test.ts) |
| P2-02 | 长视频任务停止跟踪 | 本地等待超时后降低轮询频率，保留远端号。恢复只处理当前、有效的任务。 [实现](/Users/xingyicheng/Documents/crawshrimp/core/ai_video_generation_service.py) | 第 31 分钟仍运行的任务可跨重启取回迟到结果，已删除和已被替换的旧运行不会下载。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_ai_video_generation_service.py) |
| P2-03 | 跨页轮询提前终止云端生图 | 为多图执行器登记独立租约，在领取和各序号结束时续期。回收时核对仍是同一份过期租约。 [实现](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/batch-routes.ts) | 覆盖跨页读取、超过 15 分钟的连续慢失败、未领取的后续序号，以及中断后恢复。 [回归](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/tests/review-recovery-d1.test.ts) |
| P2-04 | 部分审核后断点续传 | 按内容哈希和实际对象返回待传清单。完成状态与资源索引同一事务写入，允许补齐历史缺失索引。 [实现](/Users/xingyicheng/Documents/crawshrimp/core/cloud_batch_sync.py) | 旧客户端重传和新客户端续传均保留原审核结果。模拟对象已写、索引暂时失败后可恢复。 [回归](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/tests/review-recovery-d1.test.ts) |
| P2-05 | 森马上架表公式款色及日期 | 用缓存值工作簿定位工作表和行，用保留公式与样式的工作簿写回四个核验列。 [实现](/Users/xingyicheng/Documents/crawshrimp/core/semir_launch_packaging.py) | 两张工作表的核验结果逆序输入，结果仍写对行。回读核对公式、日期格式及四列内容。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_semir_launch_packaging.py) |
| P2-06 | Shopee 历史话术误报成功 | 记录发送前的消息锚点，只把目标会话中新增、方向为我方且有发送状态的同文消息视为已发送。 [实现](/Users/xingyicheng/Documents/crawshrimp/adapters/shopee-webchat-bulk-reply/bulk-send.js) | 清空输入框、历史同文、对方同文及失败状态均不能把结果置为成功。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/shopee-webchat-bulk-reply.test.js) |
| P2-07 | 巴拉排队任务重启丢失 | 实例与排队请求在同一事务入库，按原顺序原子领取，重启只恢复尚未开工的请求。 [实现](/Users/xingyicheng/Documents/crawshrimp/core/data_sink.py) | 重启后保留请求号和顺序。曾经执行的遗留实例保留历史回执供核对。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_task_instance_run_api.py) |
| P2-08 | 错误 cron 阻断其他计划 | 安装前解析每条 cron 规则，启动时单独处理旧坏规则。 [实现](/Users/xingyicheng/Documents/crawshrimp/core/adapter_loader.py) | 无效包更新保留原包。合法任务与旧坏规则并存时仍可注册并运行。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_task_schedules_scheduler.py) |
| P2-09 | 配置文件并发与写盘中断 | 同目录加锁，完整读改写后原子替换。收藏、云配置和注册回执按实际变更字段合并。 [实现](/Users/xingyicheng/Documents/crawshrimp/core/config.py) | 10 个进程各写一个字段，全部保留。模拟写失败后旧配置完整可读。并发停用任务机和改名均生效。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_script_favorites.py) |
| P2-10 | 提示词本地保存失败仍上传 | 磁盘保存失败时保留编辑器草稿并停止云同步。 [实现](/Users/xingyicheng/Documents/crawshrimp/app/src/renderer/views/LocalPromptLibrary.vue) | 注入保存故障，云端调用 0 次，页面仍可编辑当前草稿。 [回归](/Users/xingyicheng/Documents/crawshrimp/app/src/localPromptLibrarySync.test.js) |
| P2-11 | 提示词删行后复现 | 提交显式删除项与库修订号，在同一事务保存，保留已发布版本。 [实现](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/app/views/PromptLibraryView.vue) | 删除中间行、最后一行后刷新和重新打开，结果一致。过期修订号阻止覆盖。 [回归](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/tests/prompts.test.ts) |
| P2-12 | 提示词导入或批量保存半成功 | 整批预校验，库、模板、删除项和审计在同一 D1 事务写入。 [实现](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/prompt-routes.ts) | 后行无效、混入他库 ID 和事务末尾错误均零部分写入，修正后重试只保存一份完整结果。 [回归](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/tests/prompts.test.ts) |
| P2-13 | 提交后模板通过率失真 | 通过数包括已批准及随后已提交的素材，延续原有全部生成图作为分母的口径。 [实现](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/worker/dashboard-routes.ts) | 待审、批准、拒绝、已提交各一张得到 2/4。单张已批准素材提交后仍为 100%。 [回归](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/src/tests/dashboard.test.ts) |
| P2-14 | SDK 多条件表单无法安装 | 运行时接受单条规则和规则数组，沿用渲染器的全部条件均满足语义。 [实现](/Users/xingyicheng/Documents/crawshrimp/core/models.py) | 单条、多条清单均经安装入口往返读取，表单显示和隐藏按条件生效。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_adapter_loader.py) |

## P3 修复明细

| 编号 | 场景 | 修复 | 验收证据 |
| --- | --- | --- | --- |
| P3-01 | 更新日志版本串用 | 按目标版本取日志并核对响应版本，再按来源回退。 [实现](/Users/xingyicheng/Documents/crawshrimp/app/src/updateService.js) | 模拟两个镜像发布不同步，弹窗只显示待下载版本的说明。 [回归](/Users/xingyicheng/Documents/crawshrimp/app/src/updateService.test.js) |
| P3-02 | StaffDeck 排队回执误报启动 | MCP 工具协议区分预演、已排队和已启动，保留排队请求号。 [实现](/Users/xingyicheng/Documents/crawshrimp/integrations/staffdeck-mcp/staffdeck_mcp/server.py) | 按真实后端响应形状验证三个状态及工具协议，预演调用后端次数为 0。 [回归](/Users/xingyicheng/Documents/crawshrimp/tests/test_staffdeck_mcp.py) |
| P3-03 | CI 遗漏桌面与云端回归 | 桌面默认发现 renderer 的 `.test.mjs`，CI 配置媒体用例所需 Python，同时运行审批台类型检查和两个云端测试套件。 [实现](/Users/xingyicheng/Documents/crawshrimp/app/package.json) | 本地执行相同入口，包含既有 9 项图片溯源测试及实际图片、PDF 解码。 [CI 配置](/Users/xingyicheng/Documents/crawshrimp/.github/workflows/build-desktop.yml) |

## 最终全量复测

| 套件或检查 | 结果 |
| --- | --- |
| Python 后端与业务，含 StaffDeck | 1,835 通过、1 跳过，另有 215 个子测试通过 |
| 根目录适配器与跨层 JavaScript | 1,412 通过 |
| 桌面默认测试，含图片溯源、真实图片及 PDF 解码 | 558 通过 |
| 云端审批台 Vitest | 276 通过，覆盖 17 个测试文件 |
| 1XM 代理 | 11 通过 |
| 百炼与 Seedance CLI | 24 通过 |
| 随仓浏览器操作 skill | 82 通过，另有 18 个子测试通过 |
| 构建与配置 | 桌面及审批台 Vite 构建、审批台 TypeScript 检查、深绘 manifest 的三项验收、CI 配置解析和 `git diff --check` 均通过 |

按测试文件归属去重。图片溯源 9 项已计入桌面默认命令，独立代理反复运行的定向用例和临时验证不再计数。唯一跳过项依赖个人下载目录中的 Amazon 标签 PDF 和 Excel 原样本。两端 Vite 均有大于 500 kB 的分块提示。 [跳过条件](/Users/xingyicheng/Documents/crawshrimp/tests/test_amazon_label_splitter.py:59)

全量首轮曾报两项测试错误。生图落盘测试仍模拟已经替换的数据库写法，现改用临时 SQLite，同时断言图片字节、原 URL 和实际缓存路径。桌面后端取消启动测试在高负载时较晚订阅拒绝结果，现先注册拒绝断言，再触发停止，继续验证异步进程清理完成前不能返回。两项定向回归及随后的全量均通过。 [SQLite 用例](/Users/xingyicheng/Documents/crawshrimp/tests/test_image_providers.py) · [桌面取消用例](/Users/xingyicheng/Documents/crawshrimp/app/src/backendController.test.js)

测试在独立源码副本、临时数据目录和模拟供应商下运行，使用 Node 22.23.1、Python 3.12.13 及项目已有依赖。最终将参与测试的 1,273 个文件逐一与工作树比较，路径和内容聚合 SHA-256 为 `def4a71be489e469458e35ba4a501ede06c0160678081942005a009f67d08e0c`。

主要入口为 `pytest -q -rs tests`、`node --test tests/*.test.js`、`npm --prefix app test`、`npm --prefix app run vite:build`、`npm --prefix cloud/approval-workbench run check`、`npm --prefix cloud/one-xm-proxy test`。CLI、skill 与深绘清单另走各自随仓入口。桌面媒体测试通过 `CRAWSHRIMP_TEST_PYTHON` 绑定含 Pillow、PyMuPDF 的解释器。

## 使用和发布边界

- 修复保存在本地 `main` 工作区，尚未提交或发布。StaffDeck 在初审时已是未跟踪集成，本次连同其测试一起修复和验收。工作区原有的 153 条历史制品删除记录仍保留。
- 后续发布云端审批台前，D1 须依次应用 0009 至 0012。新增结构覆盖素材就绪与审核修订、逐张生成状态、提示词草稿版本及执行器租约。已用旧行测试本地迁移和回读。 [D1 迁移目录](/Users/xingyicheng/Documents/crawshrimp/cloud/approval-workbench/migrations)
- 对既无 ETag 又没有可信内容哈希的历史素材，现有数据只能证明 R2 对象存在。需要追溯其历史字节身份时，仍需来源文件。平台 DOM 和供应商接口使用模拟响应，真实电商账号、线上 D1/R2、供应商计费、Windows 原生运行及远端 GitHub Actions 均在本次验证范围之外。
