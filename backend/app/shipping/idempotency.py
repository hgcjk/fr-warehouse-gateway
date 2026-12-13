"""幂等键。

商户 + 订单号为主、Idempotency-Key 为辅；同键不同内容返回 409；
INSERT ... ON CONFLICT DO NOTHING 抢占出单权。
"""
