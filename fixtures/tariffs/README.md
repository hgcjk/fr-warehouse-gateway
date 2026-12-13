# 价目表（示例数据）

每个渠道服务一个 JSON 文件，由 `backend/app/rating/tariffs.py` 加载，计算顺序见 `docs/adr/0004-rating-pipeline-and-tariff-validity.md`。
**金额是为演示编造的**，量级参照公开资料（每个文件的 `source` 字段写明），不是任何快递的官方或合同价。金额为欧元不含税。

| 文件 | 服务 | 派送方式 | 要点 |
| --- | --- | --- | --- |
| `colissimo_home.json` | Colissimo Domicile sans signature | home | 分档；送海外省（分区基础价 12 €）；2027-01-01 起新版（+4.1%） |
| `colissimo_pickup.json` | Colissimo Point Retrait | pickup | 分档，最大 20 kg；不送海外省 |
| `mondial_relay_pickup.json` | Mondial Relay Point Relais | pickup | 分档；科西嘉附加费 2.50 €；2026-06-15 换版 |
| `mondial_relay_home.json` | Mondial Relay Domicile | home | 首重续重；体积除数 5000；科西嘉 6 €；燃油 3.5%；最低收费 7.50 € |

字段：

- `versions[]`：`valid_from`（含）、`valid_to`（不含，`null` 为长期有效），同一服务的版本不能重叠。
- `weight_rule.type`：`bands`（`max_kg` 含端点）或 `first_additional`（首重 + 每步续重，向上取步）。
- `zones`：`mainland` / `corsica` / `overseas` 的分区基础价；**没写的分区 = 不送**（报价结果为不可用，不是加价）。
- `surcharges[]`：`amount`（固定）或 `percent`（百分比）二选一，`zones` 可限定分区。
- `max_weight_kg`、`max_length_cm`、`volumetric_divisor`（可省略，省略则只按实重）、`minimum_charge`、`transit_days`。

改价：新增一个版本，把旧版本的 `valid_to` 改成新版的 `valid_from`。
