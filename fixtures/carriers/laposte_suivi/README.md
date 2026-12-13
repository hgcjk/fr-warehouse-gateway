# La Poste Suivi v2（真接，第 2 周实现客户端）

参照：La Poste 开放平台 developer.laposte.fr，API « Suivi v2 »，`GET https://api.laposte.fr/suivi/v2/idships/{idShip}?lang=fr_FR`，请求头 `X-Okapi-Key`。
以下样本按公开文档的字段格式**编造**（包裹号、时间、文案为假），用于离线测试；只有线上演示才实时调用。

| 文件 | 场景 |
| --- | --- |
| `idships_in_transit.json` | 在途：DR1 → PC1 → ET1 |
| `idships_delivery_failed.json` | 派送失败：…→ MD2 → ND1（地址问题） |
| `idships_delivered.json` | 已签收：`isFinal: true`，DI1 |
| `idships_404.json` | 单号不存在（HTTP 404，`returnCode` 104） |

事件码（第 2 周映射到内部统一状态，需对照文档核实）：DR1 已建单待交运 · PC1/PC2 已揽收 · ET1–ET4 运输中 · EP1 等待派送 · DO1–DO3 海关 · MD2 派送中 · AG1 待自提 · ND1 无法派送 · PB1/PB2 异常 · RE1 退回寄件人 · DI1 已签收 · DI2 已退回寄件人签收。
