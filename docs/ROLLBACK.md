# 回滚预案（18 分钟，R1–R7）

触发条件：任一 Go/No-Go 判 No-Go；观察期阈值击穿；出现 P1 告警、数据不一致或安全事件。由变更经理宣布，发布经理按 R1→R7 顺序执行，不得跳步、不得并行。

## 原则

1. 先切流量，再退版本，最后退库：保证任何时刻对外只有一套可写系统。
2. 回滚不删数据：增量迁移落库的行以切换记录为准登记，必要时人工比对后处理。
3. 维护页保持开启直到回滚回归通过，避免用户看到半回滚状态。
4. 每一步有独立成功判据，失败即升级，不靠「再试一次」推进。

## 步骤与时间预算

| 序号 | 用时(分) | 累计(分) | 负责角色 | 操作 | 命令 | 成功判据 | 失败分支 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| R1 | 3 | 3 | 值班运维 | 路由回切 | `python ops/gateway_cutover.py --to trial --weight 100` | 网关与 DNS 100% 回试运行，健康检查返回 trial 标签 | 保留维护页并升级变更经理，改用负载均衡摘除 prod 节点 |
| R2 | 4 | 7 | 值班运维 | 回退应用版本 | `APP_TAG=<prev_tag> docker compose -f deploy/docker-compose.prod.yml up -d --no-deps app` | 3/3 ready，版本 = prev_tag，digest 与回滚包一致 | 从本地镜像加载重试；仍失败保持维护页并启动应急审批 |
| R3 | 4 | 11 | DBA | 回退数据库结构 | `alembic -x env=prod downgrade <prev_revision>` | `alembic current` = prev_revision，结构校验退出码 0 | 停写、用上一版快照恢复，恢复期保持维护页 |
| R4 | 3 | 14 | DBA | 数据一致性校正 | `python scripts/resync_prod.py --confirm && python scripts/reconcile.py --strict --tables members,registrations,opportunities` | resync 退出码 0 且三张写表差异 = 0 | 导出样本人工比对，维护页保持开启直至归零 |
| R5 | 1 | 15 | 后端负责人 | 解冻试运行写入 | `python ops/freeze.py --off --env trial` | 写接口恢复 200，审计日志记录解除时间 | 手工删除冻结标记并复核，5 分钟未恢复升级 |
| R6 | 2 | 17 | 测试负责人 | 回滚后回归 | `python scripts/smoke_test.py --base-url <gateway> --repeat 1` | 6/6 PASS 且版本 = prev_tag | 维持维护页，升级 P1 事故 |
| R7 | 1 | 18 | 变更经理 + 运营沟通 | 公告与登记 | 模板 C + 回滚记录 | 公告 3 渠道送达，24 小时内复盘 | 15 分钟内换备用渠道 |

## 与其他动作的时间关系

- 窗口 05:00–06:00 为回滚缓冲（60 分钟），R1–R7 合计 18 分钟，缓冲覆盖率 333%。
- 最晚安全触发时刻 05:25（G3 判定时），此时距窗口结束 35 分钟，仍可完成 18 分钟回滚并留 17 分钟余量。
- 若 05:50 之后才判定 No-Go，由变更经理批准延长至 06:20，仍在营业开始前 100 分钟完成。

## 回滚后的状态清单

| 对象 | 目标状态 | 验证命令 |
| --- | --- | --- |
| 网关 / DNS | 100% 指向试运行 | 健康检查返回 trial 标签 |
| 生产应用 | prev_tag，对外不可写 | 版本号 + 写接口 503/维护页 |
| 生产数据库 | prev_revision，数据与切换前一致 | `alembic current` + reconcile 差异 0 |
| 试运行环境 | 可写，数据未丢 | 写接口 200 |
| 用户侧 | 维护页 + 回滚公告 | 三端截图 + 公告记录 |
