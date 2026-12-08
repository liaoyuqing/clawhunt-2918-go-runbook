# 3 个 Go / No-Go 决策点判据表

版本 v1.0 · 与 `docs/RUNBOOK.md` 第 5 节一致 · 判据全部可机检（脚本证据见 evidence/）

## 总览

| 决策点 | 时刻 | 决策角色（签字） | 否决角色 | 通过则 | 失败则 |
| --- | --- | --- | --- | --- | --- |
| G1 迁移核对后 | 03:55–04:00 | DBA + 发布经理 | 变更经理 | 进入 S09 部署 | 执行 R1–R3，按模板 C 通报 |
| G2 冒烟之后 | 04:45–04:50 | QA + 发布经理 | 变更经理 | 进入 S12 切流 | 不切流，执行 R1–R3 |
| G3 观察期后 | 05:30 | 变更经理 + 业务验收代表 | 变更经理一票否决 | 进入 S14 关闭维护页 | 立即执行 R1–R7，24 小时内复盘 |

## G1 迁移核对后（03:55–04:00）

| 编号 | 判据 | 阈值 / 期望值 | 采集方式 | 证据文件 |
| --- | --- | --- | --- | --- |
| G1-1 | 7 张表（账号表 + 6 张业务表）行数差 | 每表 = 0 | `reconcile.py --strict` 逐表 count | evidence/reconcile-g1.json |
| G1-2 | 行内容校验和差 | 每表 = 0 | 按主键排序后逐行 sha256 聚合 | 同上 |
| G1-3 | 金额合计差 | = 0 分（fee_cents、amount_cents 两列） | sum() 对比 | 同上 |
| G1-4 | 软删除计数差 | = 0 行 | deleted_at IS NOT NULL 计数 | 同上 |
| G1-5 | 最大更新时间 | 目标 ≥ 源，差值 ≤ 0 秒 | max(updated_at) 对比 | 同上 |
| G1-6 | 迁移日志 | error = 0、skip = 0、重试 = 0、耗时 ≤ 25 分钟 | migrate_delta 日志与退出码 | evidence/migrate-delta.json |
| G1-7 | 目标库健康 | 超 60s 事务 = 0、连接占用 < 70% | pg_stat_activity 查询 | evidence/precheck-g1.txt |

判定规则：7 条全满足才放行；任一条不满足即 No-Go，不允许「先上线后补数据」。

## G2 冒烟之后（04:45–04:50）

| 编号 | 判据 | 阈值 / 期望值 | 采集方式 | 证据文件 |
| --- | --- | --- | --- | --- |
| G2-1 | 冒烟用例 | 6/6 PASS（6 条用例：登录、会员档案、活动报名、商机流转、知识库检索、小程序认证） | smoke_test.py 逐条断言 | evidence/smoke-g2.json |
| G2-2 | 延迟 | 6 条用例 P95 ≤ 800ms | 每条 5 次采样取 P95 | 同上 |
| G2-3 | 错误 | 5xx = 0；负向用例 401、409 各命中 1 次 | 响应码统计 | 同上 |
| G2-4 | 应用日志 | ERROR 条数 = 0（部署后 10 分钟） | 容器日志 grep | evidence/app-errors-g2.log |
| G2-5 | 数据库版本 | `alembic current` = head，revision 与发布单逐字符比对 1 次一致 | alembic current 输出 | evidence/alembic-current.txt |
| G2-6 | 镜像一致性 | digest 与发布单一致、副本 3/3 ready（3 个副本全部就绪） | compose ps + 镜像 inspect | evidence/postdeploy.json |
| G2-7 | 维护页 | GET / 返回 503 维护页、探针写接口 201 | postdeploy_check.py | 同上 |

判定规则：7 条全满足才切流；冒烟非幂等项失败不重试，读数类可重试 1 次。

## G3 观察期后（05:30）

| 编号 | 判据 | 阈值 / 期望值 | 采集方式 | 证据文件 |
| --- | --- | --- | --- | --- |
| G3-1 | 5xx 率 | ≤ 0.1%（30 分钟窗口） | 网关指标 60s 采样 30 个点 | evidence/observe-g3.json |
| G3-2 | 延迟 | P95 ≤ 800ms，P99 ≤ 1500ms | 同上 | 同上 |
| G3-3 | 告警 | P1/P2 = 0 条，P3 ≤ 3 条且已登记处理人 | 告警平台导出 | evidence/alerts-g3.csv |
| G3-4 | 核心漏斗 | 登录、报名、商机流转成功率 ≥ 试运行基线 80% | 业务埋点对比 baseline.json | evidence/funnel-g3.json |
| G3-5 | 二次核对 | 观察期新增样本后 reconcile 差异 = 0 行 | reconcile.py 二次执行 | evidence/reconcile-g3.json |
| G3-6 | 容量 | DB 连接 < 80%、复制延迟 < 5s | pg_stat_activity / 复制视图 | evidence/precheck-g3.txt |
| G3-7 | 回滚余量 | ≥ 18 分钟（05:42 前触发窗口内完成，之后用窗口外缓冲） | 时钟差计算 | 切换记录 |

判定规则：7 条全满足才宣布切换完成；任一条不满足立即回滚，不得「观察一下再说」。
