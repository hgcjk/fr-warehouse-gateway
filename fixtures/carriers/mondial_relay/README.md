# Mondial Relay（SOAP，出运单为模拟，重点渠道）

参照：Mondial Relay Web Service 文档 v5.6 https://www.mondialrelay.nl/media/108940/Web-Service-solution-V5.6.pdf ，方法 `WSI2_CreationEtiquette`，地址 `https://api.mondialrelay.com/Web_Services.asmx`。
v1 对接 `backend/mock_services/mondial_relay.py`。样本里的品牌 `MOCKMR01`、私钥 `mock-private-key` 是模拟服务的值，**不是**文档里的公开测试凭证（那组凭证只放 `.env`）。

| 文件 | 内容 |
| --- | --- |
| `WSI2_CreationEtiquette_request.xml` | 适配器发出的 SOAP 请求（Point Relais `24R`，网点 020563） |
| `WSI2_CreationEtiquette_response_ok.xml` | 成功：`STAT 0` + `ExpeditionNum` + `URL_Etiquette` |
| `WSI2_CreationEtiquette_response_stat97.xml` | **HTTP 200** 但 `STAT 97`（安全码错误） |
| `WSI4_PointRelais_Recherche_request.xml` | 自提点查询请求（`Pays=FR`、`CP=20000`、`NombreResultats=3`，参数顺序同 v5.6 文档） |
| `WSI4_PointRelais_Recherche_response_ok.xml` | 成功：`STAT 0` + 2 个网点（逗号小数坐标、周一到周六营业、周日 `0000`） |
| `WSI4_PointRelais_Recherche_response_stat95.xml` | **HTTP 200** 但 `STAT 95`（品牌账号未激活之类的业务错误，码义待核对） |

安全码：按文档规定的参数顺序把各参数值拼接，再拼上私钥，MD5 后转大写。

STAT → 错误分类（`app/carriers/mondial_relay`）：`0` 成功；`98`、`99` → Retryable；`97` 及其余非 0 → Permanent。
模拟服务用到的码：1 品牌无效、20 重量无效、30/31 目的地或网点无效、80、97、99。码义按文档附录整理，**需再对照 v5.6 码表核实**。

模拟场景（`NDossier` 后缀）：`-SIM500`、`-SIM429`、`-SIM99`、`-SIM80`、`-SIMTIMEOUT`。Mondial Relay 无法按 `NDossier` 查单，所以出单超时后只能转人工（`LookupNotSupportedError`）。

`WSI4_PointRelais_Recherche` 模拟：安全码错误 → `STAT 97`；`CP` 不是 5 位数字 → `STAT 30`；`CP` 以 `00` 开头 → `STAT 0` 但 `PointsRelais` 为空；其余返回 `min(NombreResultats, 5)` 个假网点（编号 6 位、坐标逗号小数、周一到周六营业、周日 `0000`）。

## 实测公开测试凭证（2026-12-13）

用文档正文给的 `BDTEST13` / `PrivateK` 调正式地址的 `WSI4_PointRelais_Recherche`（`Pays=FR`、`CP=20000`、`NombreResultats=3`）：HTTP 200，但 `STAT 95`，没有返回网点。按码表 95 大致是“品牌账号未激活”（待核对），即这组公开凭证目前可能已不能查自提点。
文档示例代码里的另一组 `BDTEST12` / `MRT_2012` 还没试。若都不可用，按开发流程的砍范围顺序，“Mondial Relay 自提点也改为模拟”。

## 实测 BDTEST12（2026-12-13）

用 `scripts/probe_mondial_relay.py`（经 `GuardedAdapter`，限速每秒 1 次）以文档示例代码里的 `BDTEST12` 调正式地址的 `WSI4_PointRelais_Recherche`（`CP=20000`、`NombreResultats=3`）：同样返回 `STAT 95`。两组公开测试凭证都不能查自提点，按开发流程的砍范围顺序，v1 的 Mondial Relay 自提点改用模拟服务；拿到正式商户账号后只需在 `.env` 填凭证、把 `MONDIAL_RELAY_BASE_URL` 指向正式地址。
