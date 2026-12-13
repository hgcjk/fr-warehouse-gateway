# 第 1 周复盘（地基）· 2026-12-13 · v0.6.0

## 关卡检查
| 关卡 | 结果 |
| --- | --- |
| `POST /quotes` 对 2.3 kg 发往 20000 Ajaccio 返回按价排序的渠道，科西嘉附加费已计入 | 通过（`tests/test_quotes_api.py`） |
| 运价单元测试全绿 | 通过 |
| 测试跑在 PostgreSQL 上 | 通过：本地 Docker PostgreSQL 197 个测试全过，CI 起 postgres 服务且 `pg` 测试必跑 |
| `npm run dev` 打开后台空壳并调通 `/health` | 通过：登录后右上角显示“后端正常”（v0.6.0） |

## 做完的
- 用户故事、5 篇 ADR、数据模型与首个 Alembic 迁移；默认库切到 PostgreSQL。
- 运价引擎（Decimal、固定管道、价目表生效日期）与 `POST /quotes`。
- 快递适配层：`CarrierAdapter`、错误分类、Colissimo / Mondial Relay 模拟服务、三个桩渠道、fixtures、契约测试。
- 原计划第 2 周的部分提前做了：每渠道令牌桶限速、重试（429 按 `Retry-After`）、自提点缓存（Redis 24 h），统一由 `GuardedAdapter` 包装。
- CI：ruff + pytest（PostgreSQL）+ OpenAPI 契约一致性。前端：Vue 3 + Element Plus 空壳、布局、登录页、由 openapi 生成 TS 类型，lint 0 警告。

## 没做完 / 挪到第 2 周
- Mondial Relay 自提点真实查询：公开测试凭证 `BDTEST13` 返回 `STAT 95`，`find_pickup_points` 仍未实现。
- 渠道降级（`fallback.py`）、出单幂等仍是占位，按计划在第 2 周做（模块 2、3 深挖）。

## 过程上的收获
- 从本周后半段起改为“Claude 拆任务、审代码、复核，DeepSeek 写代码”：两张任务单（前端 lint、限速/重试/缓存）均一次通过复核。
- 坑：DeepSeek 沙箱里 pytest 临时目录被拒绝访问，它花时间去绕；已在执行规则里写明遇到就如实报告、不要绕。任务超时（20 分钟）时 worker 会写出已改文件清单，由 Claude 发续做任务单。
- TypeScript 固定 5.9（7 与 typescript-eslint 冲突）。

## 第 2 周调整
- 限速、重试已提前完成，腾出的时间优先给出单幂等的并发测试（PostgreSQL `ON CONFLICT`）。
- 适合交给 DeepSeek 的：La Poste Suivi 追踪适配、比价页、订单列表页；幂等状态机的设计和并发测试由 Claude 先定契约再拆。
