# 会员空间平台生产切换 Runbook 交付包

本仓库是「会员空间平台」生产切换（应用升级 + 数据库迁移 + 网关切换）的可执行 Runbook 与演练工程。
所有数据、域名、口令均为虚构演示值，不含任何真实客户信息或生产凭据。

## 一、交付物

| 文件 | 说明 |
| --- | --- |
| docs/RUNBOOK.md | 主 Runbook：窗口与时间线、15 步操作、3 个 Go/No-Go 决策点、回滚预案、沟通模板、打勾记录表 |
| docs/RUNBOOK.pdf | 可打印版（随 RUNBOOK.md 生成，逐节排版） |
| docs/timeline.yaml | 单一事实源：窗口、缓冲、阶段、15 步、3 决策点、R1-R7 回滚步骤 |
| docs/GO-NOGO.md | 决策点判据表（角色、量化阈值、失败动作） |
| docs/ROLLBACK.md | 回滚预案与触发条件、最晚安全触发时刻 |
| docs/COMMUNICATION.md | 4 个沟通模板（A 维护预告、B 切换开始、C 上线完成、D 回滚公告） |
| docs/ROLES.md | RACI 角色分工 |
| docs/CHECKLIST-TEMPLATE.md/.csv | 打勾记录表模板（19 行，含执行人、计划时间、实际时间、判据） |
| docs/REHEARSAL.md | 本地演练记录（Go 路径 + No-Go 回滚路径，含实际打勾时间） |
| docs/gantt.mmd / gantt.png / gantt.svg | 甘特图（源文件 + 渲染图） |
| ops/ | 切换动作脚本：召集点检、回滚包核验、维护页、写入冻结、网关切换、审计 |
| scripts/ | 数据动线脚本：造数、全量装载、增量迁移、核对、部署自检、冒烟、观察、预检、回正 |
| rehearsal/ | 本地演练环境（docker compose：PG16 + pgvector、Redis、trial/prod 双应用、切换网关、runner） |
| tools/ | 自检与产物生成（selfcheck、甘特图、PDF、compose 静态检查、演练编排器） |
| deploy/docker-compose.prod.yml | 生产拓扑对接点（镜像标签、健康检查、环境变量注入方式） |
| tests/ | 时间线一致性、Runbook 字段完整性、网关权重路由的自动化测试 |

## 二、快速开始

    python tools/selfcheck.py                 # 文档/时间线/产物自检（0 FAIL 才算通过）
    python tools/compose_lint.py              # 演练 compose 静态检查
    python tools/make_gantt.py                # 生成 docs/gantt.png 与 gantt.svg
    python tools/make_pdf.py                  # 生成 docs/RUNBOOK.pdf
    python -m pytest tests -q                 # 自动化测试

真实演练（需要本机 Docker，会重建演练数据卷）：

    python tools/rehearsal.py --scenario both
    python tools/rehearsal.py --scenario doc  # 汇总为 docs/REHEARSAL.md

演练会依次执行 S01-S15 与 G1-G3，然后注入一次冒烟失败重放 No-Go 路径并执行 R1-R7，产出
evidence/rehearsal-tick-record.md、evidence/rollback-tick-record.md、evidence/rehearsal-run.log。

## 三、切换窗口约定

- 窗口 02:00-06:00（240 分钟，非营业时段，08:00 开门），T-0 = 03:00 冻结写入。
- 正向步骤合计 195 分钟，S12 与 S13 并行 5 分钟，步间留白 50 分钟；回滚缓冲 06:00-07:00 共 60 分钟，位于窗口之外。
- R1-R7 回滚预计 18 分钟，缓冲覆盖率 333%，最晚窗口内触发时刻 05:42（T+162），窗口外缓冲可覆盖至 06:42。
- 3 个决策点：G1 迁移核对后（03:55）、G2 冒烟与部署自检后（04:45）、G3 观察期后（05:30）。
  变更经理 CM 每个决策点均有一票否决权。

## 四、验收对照

| 验收项 | 落点 |
| --- | --- |
| 每步含负责角色、耗时、命令、成功判据、失败分支 | docs/RUNBOOK.md 第 4 节 10 列表格；docs/timeline.yaml 每步 role/command/success/failure 字段 |
| 3 个决策点含决策角色与可量化判据 | docs/RUNBOOK.md 第 5 节（G1 6 条、G2 7 条、G3 7 条）；docs/GO-NOGO.md |
| 甘特图总时长 ≤4h 且回滚缓冲 ≥1h | docs/gantt.png；timeline.yaml 中 window.minutes=240、buffer.minutes=60 |
| docker compose 演练并提交带实际时间的打勾记录 | tools/rehearsal.py + evidence/*-tick-record.md + docs/REHEARSAL.md |

## 五、注意

- 演练环境的口令/令牌只存在于 rehearsal 与演练编排器的演示常量中，生产真实凭据一律由部署平台注入。
- 生产切换前必须替换 docs/timeline.yaml 中的占位域名与版本号，并按 docs/ROLLBACK.md 生成回滚包。
