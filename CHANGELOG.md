# Changelog

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [1.3.0] - 2026-12-14

### Added
- 运单作废原因与作废人入库：`shipments.cancel_reason`、`shipments.cancelled_by`（迁移 `8c3d2f4e9a1b`）；`ShipmentOut` 新增 `order_id`、`cancel_reason`、`cancelled_by`。
- 前端：运单详情显示作废原因、作废人、作废时间，运单历史加“作废原因”列；运单历史直接用 `order_id` 查询，不再按订单号反查。

- 运单列表 `GET /shipments`（按商户、状态含已作废、渠道、关键字筛选，分页）；`GET /orders` 新增 `carrier` 筛选。
- 前端概览下钻：点「运单状态分布」行打开该状态的运单明细抽屉（订单号跳订单页、跟踪号复制、面单/轨迹）；点「渠道分布」行跳订单页并按渠道 + 已出单筛选；订单页新增渠道筛选与「清除筛选」；夜间模式切换加淡入过渡。
- 前端夜间模式：石墨灰黑色板（`src/styles/theme.css`，`html.dark` 切换并覆盖 Element Plus 变量），顶栏一键切换，记住选择，未选择时跟随系统。

### Changed
- 前端界面改版：侧栏图标与胶囊选中态、顶栏状态点与用户下拉；各页去掉外层大卡片改为独立区块；概览 KPI 状态色与占比条；比价改为左参数右结果（窄屏为紧凑参数条）；订单表等宽数字、跟踪号一键复制、渠道徽章、悬浮批量操作条；价目表行摘要与紧凑费率表；异常看板统一风格。
- 前端：Element Plus 由全量注册改为按需注册（`src/plugins/element.ts`），中文语言包改用 `el-config-provider`；构建改用 Rolldown `codeSplitting` 分组，Element Plus 相关 JS 从约 970 kB（gzip 320 kB）降到 404 kB + 依赖 131 kB（gzip 共约 169 kB），去掉 `chunkSizeWarningLimit` 豁免。

## [1.2.0] - 2026-12-14

### Added
- 手动刷新单票轨迹 `POST /shipments/{id}/tracking/refresh`：与定时轮询共用 La Poste 限速桶，30 秒内重复刷新不再请求渠道。
- 订单纠错 `PATCH /orders/{id}`（仅未出单或运单失败的订单）。
- 对账导出 `GET /shipments/export.csv`（状态、日期、商户筛选，UTF-8 BOM）。
- 价目表只读 `GET /tariffs`。
- 前端：运单详情与轨迹抽屉可手动刷新轨迹；订单页多选批量出单（结果逐单汇总）与合并打印面单、订单纠错、导出对账 CSV；详情页作废与重新出单、运单历史；顶栏商户切换（不再写死 DEMO）；价目表页；管理员的商户与用户管理页（新 Key 只显示一次）。
- 用户与商户：启用数据库 `users` 表与 `merchants.api_key_hash`（配置里的演示账号与 Key 作为兜底）；新增 `admin` 角色（迁移 `4f2a9c7d1e3b`）与启动时自动创建管理员；`GET /merchants`、`POST /merchants`、`POST /merchants/{code}/rotate-key`（新 Key 只返回一次，旧 Key 立即失效）、`GET/POST/PATCH /users`（保护最后一个管理员）。
- 运单作废与重新出单（ADR 0006）：`POST /shipments/{id}/cancel`、`GET /orders/{id}/shipments` 运单历史；同一订单只允许一张有效运单（部分唯一索引），作废的保留为历史，重出参考号加 `-R1`、`-R2`；作废自动关闭告警；适配器新增可选 `cancel_label`。迁移 `adfa6ae3c857`（回退会删除已作废的运单历史）。
- 批量出单 `POST /shipments/batch`（各自最低价或统一渠道，逐单复用幂等出单，重复提交不重出）与合并面单 `POST /shipments/labels/batch.pdf`（多页 100×150 mm）。

## [1.1.0] - 2026-12-14

### Fixed
- 安全：按 id 访问的运单、面单、轨迹、告警接口补上商户隔离，商户 API Key 访问别家数据一律返回 404（不泄露是否存在）；`GET /alerts` 对 API Key 强制只返回本商户。
- 出单请求指纹只含业务意图（商户、订单号、渠道、服务、派送方式、自提点），跨调价日重放不再误报 409（ADR 0002 修订）。

### Added
- 前端：首页改为运营概览（5 张统计卡片可跳转、状态与渠道分布）；包裹详情页对失败运单可确认改用备选渠道、告警按运单精确查询；“比价出单”自动预选订单；比价页支持报价日期与渠道筛选；订单页对失败/待核实运单给出处理入口；Element Plus 等依赖拆成独立 chunk。
- `GET /dashboard/summary`：待出单、今日出单、失败/待核实运单、未解决告警及状态/渠道/轨迹分布（可按商户）。
- 失败运单在详情接口里按当前报价重算备选渠道（不入库，避免价格过期），重新打开详情页仍可确认改用。
- `GET /alerts` 支持 `shipment_id`、`merchant_code` 过滤。

## [1.0.0] - 2026-12-13

### Added
- 登录与角色（ADR 0005）：`POST /auth/login` 签发 HS256 JWT（标准库实现，不引入新依赖）、`GET /auth/me`；只读 `viewer` 与操作员 `operator`，写操作需要操作员；商户 API Key（`X-API-Key`）只能操作本商户；登录按 IP 限流；可选 CORS；生产环境仍用默认 JWT 密钥时拒绝启动。
- 结构化 JSON 日志（`LOG_JSON`）与 `X-Request-ID` 中间件；每次快递调用记一条日志（渠道、操作、耗时、重试次数、结果、真/模拟）。
- 容器化：`backend/Dockerfile`（后端与模拟服务共用镜像，启动时自动迁移）、`deploy/caddy/Dockerfile`（前端构建 + Caddy）、`deploy/Caddyfile`（同域托管、`/api` 反向代理）、`deploy/docker-compose.prod.yml`。
- 每日演示数据重置：`scripts/reset_demo.py [--with-shipments]`，`DEMO_DAILY_RESET` 开启后每天 4 点（巴黎时间）执行。
- CI 增加前端检查（类型、ESLint、构建、生成类型与契约一致）和镜像构建；按 tag 部署的流水线（默认关闭）。
- 前端接入真实登录（token 过期或 401 自动回登录页）、按角色隐藏写操作按钮、包裹详情页（面单下载、轨迹时间线、该包裹告警、人工核实与确认改用）、异常看板（筛选、分页、标记已解决）；面单改为带登录凭证下载。

### Changed
- README 改为法语主文档（附英语摘要）：本地一条命令启动、架构、真/模拟边界、设计取舍与三个踩坑故事。
- 手动关闭的告警不再因条件仍成立而被自动重新打开。

### Fixed
- La Poste 模拟服务在容器里找不到样本文件（按源码相对路径找），改为与后端一致读 `REPO_ROOT`。

## [0.7.0] - 2026-12-13

### Added
- 模块 2 出单幂等（`app/shipping/`）：状态机（非法转换抛 `InvalidTransition`）；请求指纹、参考号 `OW-<商户>-<订单号>`；`INSERT ... ON CONFLICT DO NOTHING` 抢占出单权，同业务键或同 `Idempotency-Key`（24 小时）不同内容抛 `IdempotencyConflict`；`ShippingService`：抢到的请求调渠道，没抢到的读结果或短轮询等待，`unknown` 用 `SELECT ... FOR UPDATE SKIP LOCKED` 保证只有一个请求先查后补，确认没有才用同一参考号重试，单票最多调用渠道 3 次后转人工。
- Mondial Relay 自提点查询（`WSI4_PointRelais_Recherche`，解析坐标与营业时间）和 `GET /pickup-points`（经限速与 Redis 缓存）；模拟服务支持自提点查询；`scripts/probe_mondial_relay.py` 实测正式接口：公开测试凭证 BDTEST12、BDTEST13 均返回 STAT 95，v1 自提点用模拟服务。
- 前端订单列表：状态与关键字筛选、分页且同步到 URL、状态标签、CSV 导入（结果明细）、面单与轨迹抽屉、“比价出单”带参跳转。
- 前端比价页：表单校验、按价排序结果（最低价标签、费用明细展开、不可用原因）、一键出单对话框（选订单、自提点、`Idempotency-Key` 防重、处理中轮询、降级备选确认、打开面单）；请求统一错误提示（读 `ErrorResponse`）。
- 轨迹异常判定 3 条规则（超时未更新按法国工作日计、派送失败/异常、退回）与告警同步（同一包裹同类告警只有一行，条件消失自动关闭、再成立重新打开）；轮询后即时评估，另每小时全量评估一次；接口 `GET /shipments/{id}/tracking`、`GET /alerts`、`POST /alerts/{id}/resolve`。
- 模块 4 轨迹：La Poste Suivi v2 客户端（`X-Okapi-Key`，404/104 视为暂无轨迹）与模拟服务；事件码映射到内部统一状态；法国法定假日与工作日计算（自算复活节，不引第三方库）；`TrackingPoller` 分档轮询（未查过立即、临近派送 1 小时、其它 3 小时、终态停查），事件 `ON CONFLICT` 去重；APScheduler 每 10 分钟一次，`ENABLE_SCHEDULER` 开关。
- 出单接口：`POST /shipments`（可带 `Idempotency-Key`，新建 201、已存在 200、处理中或待核实 202、冲突 409）、`GET /shipments/{id}`、`POST /shipments/{id}/confirm-fallback`、`POST /shipments/{id}/resolve`；PDF 面单 `GET /shipments/{id}/label.pdf`（100×150 mm，Code128 条码）。发件仓地址走配置。
- 模块 3 渠道降级（`app/carriers/fallback.py`）接入出单：渠道重试用尽后只在同派送方式内找最便宜的备选，差价 ≤ 1 € 或 ≤ 10% 自动切换（新渠道用新参考号 `-F1`，记录原因），超阈值返回备选让用户确认（`retry_with`）；永久错误和结果未知不降级，每票只自动降级一次。阈值可配置。
- 订单导入与列表：`POST /orders/import`（JSON）、`POST /orders/import.csv`（CSV，可带 BOM，坏行单独报告）、`GET /orders`（按出单状态、关键字过滤，分页）；`scripts/seed_demo.py` 与 `fixtures/orders/demo_orders.csv` 一键造演示商户和 10 条订单。
- 统一错误体 `ErrorResponse {code, message, details}`：HTTP 错误、参数校验错误、未捕获异常都按它返回。
- `shipments` 新增 `tracking_status`、`last_polled_at` 两列（迁移 `01547a2b97cf`），供轨迹轮询分档。
- PostgreSQL 集成测试：并发两次只出一张、Colissimo 模拟“超时但已出单”补记不重出、409 冲突、重复超时停止重试等 9 个。

### Fixed
- 两个并发出单请求偶发撞上参考号唯一索引（`ON CONFLICT` 只指定了业务键）：改为不指定冲突目标，输家一律读取赢家的记录。

## [0.6.0] - 2026-12-13

### Added
- 适配层保护上游（ADR 0003）：`app/carriers/ratelimit.py` 每渠道一个进程内令牌桶（默认每秒 2 次、突发 4 次，可按渠道覆盖）；`app/carriers/retry.py` 重试策略（最多 2 次，退避 1 s、2 s 加 0–20% 抖动，总时限 15 s；429 按 `Retry-After` 等待；永久错误与结果未知不重试）；`app/carriers/pickup_cache.py` 自提点结果缓存（Redis，24 小时，Redis 故障时降级为未命中；另有内存版）；`app/carriers/guarded.py` 用装饰器把三者套在任意适配器外，`build_registry` 默认包装所有渠道。
- 配置项 `CARRIER_RATE_PER_SECOND`、`CARRIER_RATE_BURST`、`CARRIER_RATE_OVERRIDES`、`PICKUP_CACHE_TTL_SECONDS`（`.env.example` 同步）。
- `deploy/docker-compose.yml` 新增 Redis 7 服务。
- 测试 27 个（限速、重试、缓存、包装器，含 Colissimo 模拟服务 429 场景）。

### Changed
- 前端模板按 ESLint 规则整理格式，`npm run lint` 0 警告（行为不变）。

## [0.5.0] - 2026-12-13

### Added
- `scripts/export_openapi.py`：把 FastAPI 生成的 OpenAPI 导出到 `api/openapi.yaml`，`--check` 用于 CI；测试 `tests/test_openapi_export.py` 在本地也会发现契约过期。
- GitHub Actions `.github/workflows/ci.yml`：ruff、pytest（起 PostgreSQL 服务，`pg` 测试必跑）、契约一致性检查。
- 开发依赖 `pyyaml`（此前已作为间接依赖安装，版本不变，`requirements.lock` 无变化）。

### Changed
- `GET /health` 声明响应模型 `HealthResponse`，前端可据此生成类型。

## [0.4.0] - 2026-12-13

### Added
- 快递适配层（模块 3，`app/carriers/`）：`CarrierAdapter` 接口（`quote` / `create_label` / `find_label` / `track` / `find_pickup_points`）；统一错误分类 `RetryableError`、`RateLimitedError`（带 `retry_after`）、`PermanentError`、`UnknownOutcomeError`（出单读超时）、`CarrierDisabledError`、`LookupNotSupportedError`；HTTP 状态与传输异常的统一翻译，连接 3 s / 读 10 s 超时。
- Colissimo 适配器（SLS `generateLabel` 报文，参考号放 `orderNumber`，可按参考号查单）与 Mondial Relay 适配器（SOAP `WSI2_CreationEtiquette`，MD5 安全码，`STAT` 码翻译成错误分类）。
- Chronopost、DPD、GLS 桩（调用即“渠道未启用”）；渠道注册表 `build_registry`。
- 模拟服务 `mock_services/colissimo.py`、`mock_services/mondial_relay.py`：可在测试中进程内调用，也可用 uvicorn 起 HTTP 服务；能复现 500、429、HTTP 200 + STAT 错误码、“超时但已出单”。
- 报文样本 `fixtures/carriers/`（Colissimo、Mondial Relay、La Poste Suivi v2），各目录 README 注明参照文档与模拟简化之处。
- 契约测试 54 个（`tests/contract/`）。
- 实测记录：Mondial Relay 公开测试凭证 `BDTEST13` 查自提点返回 `STAT 95`（见 `fixtures/carriers/mondial_relay/README.md`）。

### Changed
- `app/config.py` 新增渠道配置项（Colissimo / Mondial Relay 地址与凭证），`.env.example` 同步。

## [0.3.0] - 2026-12-13

### Added
- `deploy/docker-compose.yml`：本地 PostgreSQL 17（库 `warehouse`，初始化脚本另建测试库 `warehouse_test`）。
- 数据模型（`app/models/`）：merchants、users、orders、shipments（业务键 `(merchant_id, order_ref)` 唯一、`reference` 唯一、状态检查约束）、tracking_events、alerts（`(shipment_id, alert_type)` 唯一）；统一约束命名规则。
- 首个 Alembic 迁移 `199b13139f9c_initial_schema`。
- `app/db/`：`Base`、engine、`get_session` 依赖。
- PostgreSQL 集成测试（`pg` 标记）：`ON CONFLICT DO NOTHING` 只保留一条出单记录、各唯一/检查约束、金额精度、迁移与模型无差异。

### Changed
- 默认数据库从 SQLite 切到 PostgreSQL（`DATABASE_URL`），新增 `TEST_DATABASE_URL`；`.env.example` 同步。
- `alembic/env.py` 接入模型元数据并比较列类型，测试可通过 `config.attributes` 传入数据库地址。

## [0.2.0] - 2026-12-13

### Added
- 运价引擎（模块 1，`app/rating/`）：固定管道（服务范围 → 计费重 → 重量价 → 分区基础价 → 附加费 → 最低收费 → 最后取整到分），金额全程 `Decimal`；重量规则插件 `bands`、`first_additional`；价目表多版本、按 `[valid_from, valid_to)` 选版并校验不重叠；邮编分区（科西嘉 20 开头、海外省 971–976 未覆盖即不可用）。
- `POST /quotes` 比价接口：返回按价格、时效排序的可用渠道（含价格明细）和不可用渠道及原因；支持按渠道、派送方式过滤和 `quote_date` 回溯报价。
- 示例价目表 `fixtures/tariffs/`（Colissimo domicile / point retrait、Mondial Relay point relais / domicile，金额为演示编造）。
- 用户故事 `docs/stories/`、5 篇 ADR `docs/adr/`、`docs/data-model.md`。
- 测试：邮编分区、分档边界 2.999/3.000/3.001、体积重临界、附加费顺序、最低收费、取整、价目表生效日期与接口验收，共 105 个新用例。

### Changed
- `app/config.py` 新增 `TARIFFS_DIR`、`BUSINESS_TIMEZONE`（已加入 `.env.example`）。

## [0.1.1] - 2026-12-13

### Changed
- 仓库结构改为前后端分离：git 仓库根移到 `storage_v1/`，后端骨架 v0.1.0（`app/`、`tests/`、`alembic/`、`alembic.ini`、`pyproject.toml`、`requirements.lock`、`.env`、`.env.example`）并入 `storage_v1/backend/`，与已有占位结构合并；`CLAUDE.md`、`CHANGELOG.md`、`.gitignore` 放在仓库根。
- `.venv` 改到 `storage_v1/backend/.venv`，用 `py -3.12`（3.12.9）重建，按 `requirements.lock` 用 uv 安装，依赖版本不变。
- 装包与导出锁定文件改用 `uv pip`（本机 pip 会卡住）。

### Removed
- 原根目录的旧骨架和旧 `.venv`（开发流程文档仍在上级目录）。

## [0.1.0] - 2026-12-13

### Added
- 项目骨架：`pyproject.toml`、`.venv`（Python 3.12.9）、`requirements.lock`。
- `app/main.py`：`GET /health` 健康检查接口；`app/config.py`：基于 pydantic-settings 读取 `.env`。
- Alembic 初始化（`alembic/`，暂无迁移脚本）。
- `tests/test_health.py`。
- README、CLAUDE.md、.env.example、.gitignore。
