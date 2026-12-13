# 数据模型

数据库 PostgreSQL（ADR 0001）。模型代码在 `backend/app/models/`，迁移在 `backend/alembic/versions/`。
价目表不进数据库：按 ADR 0004 以带生效日期的 JSON 放在 `fixtures/tariffs/`，随代码评审，改价有 git 历史可查。

## 表

### merchants 商户
| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | bigint PK | |
| code | varchar(32) **唯一** | 商户代码，如 `DEMO` |
| name | varchar(200) | |
| api_key_hash | varchar(128) | 商户接口 API Key 的 SHA-256 十六进制哈希（不存明文，明文只在创建/轮换时返回一次） |
| created_at | timestamptz | |

### users 后台用户
| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | bigint PK | |
| username | varchar(64) **唯一** | |
| password_hash | varchar(255) | |
| role | varchar(16) | `viewer` / `operator` / `admin` |
| created_at | timestamptz | |

`admin` 拥有 `operator` 的全部权限，并可管理用户和商户（`/users`、`POST /merchants`、`/merchants/{code}/rotate-key`）。
启动时把 `DEMO_USERS` 中不存在的账号插入本表，并按 `BOOTSTRAP_ADMIN` 确保至少有一个管理员；已存在的用户不会被覆盖。

### orders 订单（CSV / JSON 导入）
| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | bigint PK | |
| merchant_id | FK → merchants | |
| order_ref | varchar(64) | 商户订单号 |
| recipient_name / address_line / city | varchar | 假数据 |
| postcode | varchar(10) | 真实邮编 |
| country | char(2) | 第一版只有 `FR` |
| weight_kg | numeric(8,3) | |
| length_cm / width_cm / height_cm | numeric(6,1) | |
| created_at | timestamptz | |

约束：`UNIQUE (merchant_id, order_ref)`。

### shipments 出单（模块 2 的核心表）
| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | bigint PK | |
| merchant_id | FK → merchants | |
| order_ref | varchar(64) | |
| order_id | FK → orders，可空 | |
| reference | varchar(40) **唯一** | 发给渠道的参考号，所有重试不变 |
| carrier / service | varchar(32) / varchar(64) | |
| status | varchar(16) | `pending` / `creating` / `created` / `failed` / `unknown` / `cancelled` |
| tracking_number | varchar(64)，可空 | |
| price_eur | numeric(10,2)，可空 | 出单时的报价 |
| idempotency_key | varchar(128)，可空 | 客户端 `Idempotency-Key` |
| request_hash | char(64) | 请求体指纹，同键不同内容 → 409 |
| attempts | int | 调用渠道次数 |
| fallback_reason | text，可空 | 降级记录 |
| last_error | text，可空 | |
| tracking_status | varchar(32)，可空，索引 | 模块 4：最新轨迹事件的内部统一状态 |
| last_polled_at | timestamptz，可空 | 上次轮询轨迹的时间（轮询分档用） |
| cancelled_at | timestamptz，可空 | 作废时间；作废后不再轮询轨迹、不再评估告警（ADR 0006） |
| created_at / updated_at | timestamptz | |

约束与索引：
- `UNIQUE (merchant_id, order_ref) WHERE status <> 'cancelled'`（部分唯一索引
  `uq_shipments_active_order`）：出单业务键，任一时刻每张订单最多一张有效运单；
  作废的行保留为历史。`INSERT ... ON CONFLICT DO NOTHING` 依赖它（ADR 0006）。
- `UNIQUE (reference)`：全局唯一；作废后重出用 `-R1`、`-R2`… 区分。
- 索引 `(idempotency_key)`、`(status)`。

### tracking_events 轨迹事件
| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | bigint PK | |
| shipment_id | FK → shipments | |
| occurred_at | timestamptz | |
| carrier_code | varchar(32) | 渠道原始状态码 |
| status | varchar(32) | 内部统一状态 |
| label | text | |

约束：`UNIQUE (shipment_id, occurred_at, carrier_code)`，轮询重复拉取不会重复入库。

### alerts 异常预警
| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | bigint PK | |
| shipment_id | FK → shipments | |
| alert_type | varchar(32) | `stale` / `delivery_failed` / `returned` |
| state | varchar(16) | `open` / `resolved` |
| detail | text | |
| opened_at / resolved_at | timestamptz | |

约束：`UNIQUE (shipment_id, alert_type)`；同一包裹同类异常只有一条，状态变化才重新打开。
