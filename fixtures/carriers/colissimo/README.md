# Colissimo（出面单为模拟，重点渠道）

参照：Colissimo 出单接口技术文档（SLS, `generateLabel`，REST/JSON）https://www.colissimo.entreprise.laposte.fr/sites/default/files/2021-05/spec_ws_affranchissement_en.pdf 。
真实接口需要合同号 `contractNumber` 和密码，所以 v1 对接 `backend/mock_services/colissimo.py`。

| 文件 | 内容 |
| --- | --- |
| `generateLabel_request.json` | 适配器发出的请求（合同号 `123456`、密码占位为假） |
| `generateLabel_response_ok.json` | 成功：`labelV2Response.parcelNumber` |
| `generateLabel_response_400_credentials.json` | 失败：HTTP 400 + `messages[].type = ERROR` |

与真实接口的差别（模拟时的简化，均在代码注释里写明）：

- 真实成功响应是 multipart（MTOM），PDF 作为附件；模拟改为 JSON，PDF 以 base64 放在 `label` 字段。
- `GET /sls-ws/SlsServiceWSRest/2.0/labels?orderNumber=` 是模拟服务**自造**的按参考号查单接口，用于演示 ADR 0002 的“先查后补”。
- 错误码 `30000`–`30220` 为示例编号，不是官方码表。

模拟场景（参考号后缀）：`-SIM500` 返回 500；`-SIM429` 返回 429 + `Retry-After: 2`；`-SIMTIMEOUT` 已出单但调用方超时。
与真实服务一样，每次成功调用都生成**新**单号，所以超时后盲目重试会重复出单。
