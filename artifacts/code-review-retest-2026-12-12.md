# 抓虾 Crawshrimp 修复与复测报告

2026 年 12 月 12 日 · 桌面版 2.5.19 · 本地 main 基于 `4cc6d7a8` 的未提交工作区

**[原审查](code-review-2026-12-12.md)的 28 项均已修复并通过本地回归。** 包括 11 项 P1、16 项 P2、1 项 P3。8 套测试共 4,255 项通过，0 失败，1 项跳过。另有 235 个子测试通过。云端类型检查以及桌面、云端的 Vite 构建通过。

## 上线前需要处理

1. 先应用 [D1 迁移 0013](../cloud/approval-workbench/migrations/0013_tmall_submit_checkpoints.sql)，再配套升级审批 Worker 和任务机。旧任务机不能领取新版天猫提交任务，新任务机也会拒绝缺少新协议标识的提交，避免混用版本时重复执行。
2. 迁移会升级符合条件且从未领取的旧任务。已尝试提交且缺少逐款回执的历史批次，需先到天猫核对商品和任务号，只给确定未提交的款新建批次。旧素材版本结果未知时，先按原版本核对。
3. 未取得生图任务号时，界面给出已有请求号供人工核对。系统不会自行补发结果未知的请求。旧视频记录缺少文件元数据时，重新授权需要人工按原角色和顺序确认素材。

## 逐项复审

三个修复子代理分别负责平台适配、桌面和云端，主会话负责天猫生图、调度、CLI、随仓执行器及发布流程，并复核跨模块调用。交叉复审补查了窗口重载、独立审批网页、旧租约续租与换机续跑。

### P1 · 11 项

| 编号 | 原问题 | 修复及验证结果 | 回归测试 |
| --- | --- | --- | --- |
| 01 | 天猫发布可能写到之前打开的商品 | 固定任务商品，逐次比对页面 URL、表单和编辑器。错页、ID 缺失或仅前缀相同都被拦截，错页样例 0 次写入。 | [错页拦截](../tests/tmall-ops-assistant-packaging-upload.test.js#L5545) |
| 02 | 天猫发布回执丢失后自动再提交 | 保留提交内容，断线后重新打开原商品只读核对。有无发布按钮两种场景均为 1 次 POST、0 次点击。 | [断线回查](../tests/tmall-ops-assistant-packaging-upload.test.js#L5585) |
| 03 | TEMU 按款制唛会切换到同企业码的其他 SKU | 绑定 SKU、SKC 和标签。原 SKU 76096921633 不再切换到同企业码的 50588044853。仅有企业码且结果不唯一时停止。 | [目标选择](../tests/temu-wash-label-create-and-download.test.js#L2175) |
| 04 | TEMU 重制洗唛会把旧洗护说明当作已更新 | 回查五项洗护符号、成分及提交字段。水洗符号提交 13 却读回 5 时保留待核对，不进入成功导出。 | [重制回读](../tests/temu-wash-label-create-and-download.test.js#L2216) |
| 05 | 千牛把旧视频归给了新生成任务 | 按同一张新任务卡取 ID、状态和视频。新任务 163470662369 仍在生成时继续轮询，不下载旧视频。 | [卡片归属](../tests/bala-ai-video-assistant-qn-img2video.test.js#L850) |
| 06 | 天猫测图超时回查会认领同商品的历史任务 | 在创建前记录素材地址和原任务集合。回查要求同一商品、已知任务号或唯一新增任务，以及完整且匹配的素材。仅有旧任务、少图、错图均不能通过。 | [归属校验](../tests/test_review_submission_recovery.py#L237) · [断线](../tests/test_review_submission_recovery.py#L368) |
| 07 | 同一批天猫生图确认可以并发启动两次 | 先保存批次运行号和每条提示词的请求号，再启动生成。两个窗口并发确认只调用一次，重复确认保留进度，重启后保留已有图片。 | [并发](../tests/test_review_submission_recovery.py#L129) · [部分完成](../tests/test_review_submission_recovery.py#L170) |
| 08 | 天猫生图在查询超时后会再次创建任务 | 超时或回执丢失后不补单。有任务号只查询原单，无任务号显示请求号供人工核对。明确失败且原配置允许时才补单，并记录新的请求号。 | [轮询](../tests/test_review_submission_recovery.py#L66) · [独立网页](../tests/test_review_submission_recovery.py#L211) · [单图](../tests/test_review_submission_recovery.py#L346) |
| 09 | 云端天猫批次部分成功后，重提会再次包含成功款 | 按批次、款、商品和审核素材版本保存平台回执。同机、换机续跑均排除成功款 A，只处理 B。B 结果未知时只读回查，旧租约不能改写新回执。 | [D1 续跑](../cloud/approval-workbench/src/tests/review-recovery-d1.test.ts#L703) · [任务机](../tests/test_cloud_job_executors.py#L683) · [回查](../tests/test_review_submission_recovery.py#L262) |
| 10 | 任务机显示已停止后仍能领取新任务 | 停止后唤醒等待，心跳结束和领取前均检查停止信号。阻塞期间显示停止中，解除阻塞后新增领取 0 次。已领取的任务允许收尾。 | [停止与领取](../tests/test_review_submission_recovery.py#L300) |
| 11 | 桌面批量生图丢失响应后，再点提交会另开一批 | 发送前持久化请求号和输入快照。断线、窗口重载均沿用原号，服务端同号去重。明确新建才换号，明确拒绝可恢复多条提示词继续编辑。 | [窗口重载](../app/src/renderer/submissionRecovery.test.mjs#L101) · [拒绝恢复](../app/src/renderer/submissionRecovery.test.mjs#L150) |

### P2 · 16 项

| 编号 | 原问题 | 修复及验证结果 | 回归测试 |
| --- | --- | --- | --- |
| 12 | 任务页用上次成功记录结束了本次排队等待 | 桌面和开发桥接都传排队号，实时状态、运行历史按同一排队号匹配。旧成功记录不能结束等待或触发同步。 | [任务页](../app/src/renderer/submissionRecovery.test.mjs#L18) · [历史记录](../tests/test_task_instance_run_api.py#L219) |
| 13 | 批量生图校验失败后，空任务一直显示运行中 | 先校验配置，再一次写入运行状态和明细。拒绝后草稿可编辑、可删除，保留其他运行批次。历史空运行记录启动时转待核对。 | [校验](../tests/test_ai_image_service.py#L35) · [旧记录](../tests/test_ai_image_data_sink.py#L47) |
| 14 | 重启后视频待提交记录沿用已失效的目录授权 | 重启先查原请求。已落库直接恢复，未落库重新授权目录和素材，校验已有文件信息、角色和顺序后沿用原号。 | [重选](../app/src/renderer/utils/aiVideoGenerationWorkbench.test.js#L613) · [落库核对](../tests/test_ai_video_generation_service.py#L967) |
| 15 | 生图参考文件读取失败后仍以缺图请求执行 | 主图或参考图缺失、无法解码时，显示具体文件并在创建前停止。缺图和坏图均为 0 次创建，正常带图和纯文本分别成功。 | [输入校验](../tests/test_review_submission_recovery.py#L96) |
| 16 | 图片工作台将零张结果记为完成并停止回查 | 零张图片且有任务号时继续按原号查询，迟到结果可恢复且不另开任务。零张且没有查询信息时记为结果未知。 | [迟到图片](../tests/test_ai_image_service.py#L51) · [缺失回执](../tests/test_ai_image_service.py#L93) |
| 17 | 抓取看板重复点击只返回上次已结束的任务 | 手动抓取按用户保存待确认请求号，与定时任务分开。同一次操作并发到达只入队一次，结束后新操作创建新任务。 | [抓取幂等](../cloud/approval-workbench/src/tests/review-recovery-d1.test.ts#L787) |
| 18 | 回收旧租约时可能把持有新租约的机器标为空闲 | 任务状态、事件和机器释放在同一事务中校验原租约。旧回收和旧续租延迟返回均不清空新任务，机器保持忙碌。 | [回收](../cloud/approval-workbench/src/tests/review-recovery-d1.test.ts#L814) · [续租交错](../cloud/approval-workbench/src/tests/review-recovery-d1.test.ts#L993) |
| 19 | 回收 100 个任务时机器释放语句绑定了 101 个参数 | 消除超长绑定列表。分别回收 99、100、101 个过期任务，核对机器、任务、事件及关联生成请求的一致性。 | [批量回收](../cloud/approval-workbench/src/tests/review-recovery-d1.test.ts#L856) |
| 20 | 同一个任务机生图请求并发到达会生成两份回执 | 以实际写入的派发任务为准，原子创建或复用唯一生成回执。并发请求返回同一对 ID，含冒号的不同参数组合也不会混淆。 | [并发派发](../cloud/approval-workbench/src/tests/review-recovery-d1.test.ts#L892) · [键冲突](../cloud/approval-workbench/src/tests/review-recovery-d1.test.ts#L925) |
| 21 | 定时任务初始化失败后留下互相矛盾的状态 | 把运行目录等初始化纳入失败处理。注入只读目录和磁盘写满错误后，计划、实例、运行记录和实时状态均结束并保留错误。 | [异常注入](../tests/test_review_submission_recovery.py#L324) |
| 22 | Shopee 群发预演会清掉客服已有的草稿 | 预演只读检查输入框。已有草稿及检查期间的新输入均保留，原样例未触发输入事件。 | [草稿保护](../tests/shopee-webchat-bulk-reply.test.js#L68) |
| 23 | 深绘一个文件超时会抹掉同批其他文件的结果 | 按本批文件 ID 合并结果。第 400 轮超时时保留成功、失败和原错误，仅将仍在处理的文件改为待核对。 | [批次超时](../tests/shenhui-new-arrival-upload-to-deepdraw.test.js#L448) |
| 24 | Lazada 创建优惠券失败时也能显示成功 | 登录页和否定通知均判失败。成功须有本次新活动号或目标列表中新出现的匹配活动。页面提供店铺标识时额外核对。 | [失败和成功](../tests/lazada-voucher-site-recovery.test.js#L305) |
| 25 | 视频 CLI 先创建任务再校验等待参数 | 两个 CLI 在提交前校验等待参数。非数字、非正、无限和过大输入均为 0 次 POST。已受理后等待报错会给出原任务号及查询方式。 | [两套 CLI](../tests/review-side-effects.test.js#L11) |
| 26 | 随仓浏览器脚本执行器遇到超时会重放整个写入阶段 | 超时或浏览器上下文销毁时默认不重放。写入阶段只执行一次，仅显式声明的只读阶段可以恢复重试。 | [只读恢复](../skills/crawshrimp-skill/tests/test_phase_runner.py#L186) · [写入保护](../skills/crawshrimp-skill/tests/test_phase_runner.py#L209) |
| 27 | 滚动发布在新包上传前删除旧包 | 先上传缺失的版本包并逐字节回读，再替换和核验清单，最后清理旧文件。模拟上传中断、包损坏、两份清单分别失败，旧清单引用仍可读取。 | [模拟发布](../tests/review-side-effects.test.js#L42) |

### P3 · 1 项

| 编号 | 原问题 | 修复及验证结果 | 回归测试 |
| --- | --- | --- | --- |
| 28 | 生图活动任务查询存在两个同名实现 | 保留一个活动查询实现。插入 501 条更新的历史记录后，仍能找出顶层已完成的活动子任务及有查询信息的旧空结果，并实际调度恢复。 | [查询及调度](../tests/test_ai_image_data_sink.py#L20) |

## 全量复测

| 范围 | 本地入口 | 修复前通过 | 本轮通过 |
| --- | --- | ---: | ---: |
| 核心及业务 Python | `python -m pytest -q -rs tests` | 1,835 | 1,859 |
| 适配器及根目录 JS | `node --test --test-concurrency=4 tests/*.test.js` | 1,412 | 1,423 |
| 桌面 | `npm --prefix app test` | 558 | 564 |
| 云审批工作台 | `npm --prefix cloud/approval-workbench run check` | 276 | 291 |
| 1XM 代理 | `npm --prefix cloud/one-xm-proxy test` | 11 | 11 |
| 百炼 CLI | `npm --prefix integrations/bailianCLI test` | 14 | 14 |
| Seedance CLI | `npm --prefix integrations/seedanceCLI test` | 10 | 10 |
| 随仓技能 | `python -m pytest -q -rs skills/crawshrimp-skill/tests` | 82 | 83 |
| **合计** | | **4,198** | **4,255** |

通过数较基线增加 57。核心 Python 另有 215 个子测试通过，随仓技能另有 20 个。[亚马逊标签样本测试](../tests/test_amazon_label_splitter.py#L59) 缺少配套 PDF 和 Excel，按原条件跳过。Python 有 603 条警告，主要涉及弃用接口。两次构建均保留压缩后超过 500 kB 的代码块提示。

- 使用隔离的源码副本、独立 HOME、临时数据目录、模拟平台和本地 Miniflare。全量副本中 1,062 个受版本控制的项目文件、5 个新增源码及测试文件均与工作区逐字节一致。`git diff --check` 通过。
- 桌面额外执行 `npm --prefix app run vite:build`，云端 check 包含 `tsc --noEmit`、17 个测试文件和构建。25 个适配器的 100 个任务及 SDK 模板的 1 个任务均通过清单与脚本检查。
- 从[原复现包](code-review-2026-12-12-probes.zip)提取天猫、TEMU、千牛、Shopee、深绘、Lazada、视频 CLI 共 7 个脚本，保留原输入，调整结果读取和预期断言后重放，全部通过。其他原始触发条件由表中回归覆盖。第 27、28 项原为静态发现，本轮增加了行为验证。专项重放及重复执行均未计入总数。

## 验证范围

平台写入、登录跳转、消息发送、付费生成、发布中断均以本地模拟验证。D1 在本地运行迁移及事务测试。桌面验证涉及组件逻辑、桥接和构建，未完整操作 Electron 界面或在 Windows 实机验收。未连接真实店铺、调用付费生成、执行生产迁移、发布安装包或运行线上 GitHub Actions。本轮没有提交、推送或部署。
