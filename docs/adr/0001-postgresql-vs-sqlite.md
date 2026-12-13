# ADR 0001：PostgreSQL 作为主库，SQLite 只给纯单元测试

状态：已采纳（2026-12-13）

## 背景
出单幂等依赖数据库唯一约束和 `INSERT ... ON CONFLICT DO NOTHING` 做并发兜底（见 ADR 0002）。SQLite 是整库写锁，并发竞态测不出来；`ON CONFLICT` 的语法和返回行为也与 PostgreSQL 不同（如 `RETURNING` 对冲突行的处理、事务隔离级别）。线上部署用 PostgreSQL。

## 决定
- 本地开发、集成测试、线上都用 PostgreSQL 17，本地由 `deploy/docker-compose.yml` 启动。
- 默认 `DATABASE_URL` 指向 PostgreSQL（`postgresql+psycopg://...`），由 `.env` 配置。
- 不碰数据库的单元测试（运价引擎、错误分类、异常规则）不需要任何数据库。
- 需要数据库的测试打 `@pytest.mark.pg` 标记；没有可用的 PostgreSQL 时这些测试被跳过并在输出中说明，CI 里通过 `services: postgres` 必跑。
- 模型只用两种库都支持的类型（`Numeric`、`JSON`、`DateTime(timezone=True)`），迁移以 PostgreSQL 为准。

## 备选方案
- 全程 SQLite：零安装，但幂等并发测试是假的，面试一问就穿。
- 第 2 周再切：要返工迁移和测试，文档估计多花约 0.5 h。

## 代价
本机要装 Docker（或原生 PostgreSQL）；CI 要起数据库服务，跑得稍慢。
