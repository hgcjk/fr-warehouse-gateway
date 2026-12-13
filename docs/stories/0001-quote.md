# 故事 1：比价

作为仓库操作员，我希望输入包裹的重量、尺寸和目的地邮编后，系统列出所有可用渠道的价格和时效（按价格从低到高），以便不用手动比价。

验收：

```
Given 一个 2.3 kg、30×20×15 cm、发往 20000 Ajaccio 的包裹
When  POST /quotes
Then  返回按价格升序排列的可用渠道，每条含价格（EUR，两位小数）、时效、价格明细
And   有科西嘉附加费的渠道，明细里有一行“科西嘉附加费”且已计入总价

Given 一个发往 97400 Saint-Denis（留尼汪）的包裹
When  POST /quotes
Then  不送海外省的渠道出现在 unavailable 列表里，原因是“目的地不在服务范围”，而不是被加价

Given 一个 31 kg 的包裹（超过所有渠道上限）
When  POST /quotes
Then  available 为空，unavailable 里每个渠道都写明“超过最大重量”，HTTP 仍返回 200

Given 请求里带 quote_date = 2026-06-30
When  POST /quotes
Then  使用当天有效的那一版价目表计算，便于回溯历史报价
```
