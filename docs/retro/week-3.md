# 第 3 周复盘（前端与上线，本地版）· 2026-12-13 · v1.0.0

## 范围调整
用户决定先不接公网：不租 VPS、不买域名。关卡从“公网 HTTPS 地址走完主流程”改为“本地用 docker compose 按线上形态（Caddy 同域 + 自动迁移 + 演示数据）走完主流程”。代码推到了 GitHub（hgcjk/fr-warehouse-gateway），部署流水线 `deploy.yml` 写好但用仓库变量 `DEPLOY_ENABLED` 关着。

## 关卡检查（`docker compose -f deploy/docker-compose.prod.yml up --build`，打开 http://localhost）
| 项 | 结果 |
| --- | --- |
| 启动即可用 | 通过：api 容器自动迁移、空库自动灌演示数据并出 4 单；日志为 JSON，每次快递调用一条 `carrier_call`（mode=mock） |
| 登录与角色 | 通过：viewer 看不到出单/导入/标记解决按钮，直接调写接口 403；operator 可操作；未登录 401；登录 10 次/分钟后 429 |
| 比价 → 出单 | 通过：operator 从订单列表“比价出单”带参进入，选 Mondial Relay 自提点出单成功（跟踪号 00000001） |
| 详情与轨迹 | 通过：包裹详情页显示基本信息、下载面单（带凭证，200 application/pdf）、轨迹时间线 |
| 异常看板 | 通过：轮询后出现“派送失败”告警，标记已解决后消失 |
| 安全响应头 | 通过：nosniff、X-Frame-Options DENY、Referrer-Policy；响应带 X-Request-ID |

测试：后端 422 个（含 PostgreSQL 集成）全过，ruff 无报错，契约一致，前端 lint 0、构建通过，两个镜像本地构建通过。

## 本周修的问题
- 联调发现 La Poste 模拟服务在容器里按源码相对路径找样本文件，导致轮询全部失败；改为读 `REPO_ROOT`。单元测试覆盖不到这种“部署形态才出现”的问题，所以本地按线上形态整套跑一遍是必要的。
- worker 控制台被点一下会进入 QuickEdit 暂停，DeepSeek 写完 T014 后 worker 卡在自检前 20 多分钟；已在 worker 启动时关闭 QuickEdit，等待结果一律设 20 分钟上限并主动报告。

## 仍未做（v1.0.0 之后）
- 公网部署（需要 VPS 与域名，或用 Cloudflare Tunnel 临时暴露）。
- Mondial Relay 运单轨迹改用 `WSI2_TracingColis`；La Poste 追踪客户端接限速器。
- 前端按路由拆包（主包 > 500 kB）；详情页的告警目前前端过滤，可在后端加 `shipment_id` 参数。
- 法语 2 分钟项目讲解、简历链接（面试准备，不在代码里）。
