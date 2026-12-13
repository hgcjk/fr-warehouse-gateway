# ADR 0002：出单幂等键与面单状态机

状态：已采纳（2026-12-13），实现于第 2 周

## 背景
同一订单可能被重复点击、被前端重试或被并发请求，每次出单都要付运费、贴面单。快递接口超时时，我们不知道对方是否已出单。

## 决定
- **业务键**：`(merchant_id, order_ref)` 唯一。客户端可另传 `Idempotency-Key` 请求头作辅助，服务端保存请求体指纹（规范化 JSON 的 SHA-256）；同键不同指纹返回 409。
- **并发兜底**：`INSERT INTO shipments ... ON CONFLICT (merchant_id, order_ref) DO NOTHING RETURNING id`。拿到 id 的请求才调用快递；其余请求读已有记录，状态未终结时短轮询等待（上限 15 s），超时返回 202 + 当前状态。不用 Redis 锁。
- **状态机**：`pending → creating → created | failed | unknown`；`unknown → created`（查到）或 `unknown → creating`（确认没有后重试）。非法转换抛异常。
- **先查后补**：`unknown` 不能直接重试，先用同一参考号（`shipment.reference`，重试全程不变）向渠道查单。
- **窗口**：业务键对已出单订单永久有效；`Idempotency-Key` 保留 24 小时。

## 备选方案
- Redis 分布式锁：多一个组件，锁过期与长调用的边界难讲清楚，且数据库约束已经够用。
- 只用客户端 token：客户端换 token 就能重复出单，业务键才是真相。

## 代价
`unknown` 状态需要渠道支持按参考号查单；不支持的渠道只能人工处理。

## 修订（v1.1）：请求指纹只含业务意图字段

请求指纹原先还包含价格、收发件人、包裹与仓库地址，但这些字段来自价目表、订单和配置，并不是调用方的意图。价目表跨生效日调整或仓库地址配置变更后，同一订单用同一幂等键重放会被误判为“不同请求”而返回 409。现在指纹只保留 `merchant_code`、`order_ref`、`carrier`、`service`、`delivery_mode` 与 `pickup_point_id`。
