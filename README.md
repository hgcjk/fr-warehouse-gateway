# storage_v1 · 海外仓尾程网关

从这一版开始，项目的所有东西都放在这里（git 仓库根）。当前版本 **0.7.0**：后端有 `/health` 和 `POST /quotes`（运价引擎，见 docs/adr/0004），数据库为 Docker 起的 PostgreSQL（见 docs/adr/0001），快递适配层与 Colissimo / Mondial Relay 模拟服务已就位，适配层自带每渠道限速、重试（429 按 Retry-After）和自提点缓存（见 docs/adr/0003），CI 跑 ruff + pytest（PostgreSQL）+ 契约检查；前端 `frontend/` 为 Vue 3 + Element Plus 后台空壳（见 docs/adr/0005）。第 2 周主流程已通：订单导入 → 比价 → 出单（幂等、超时先查后补、同派送方式降级、PDF 面单）→ La Poste 轨迹轮询与 3 条异常告警；前端有比价出单页和订单列表。
开发流程见上级目录的《海外仓尾程网关 · 软件开发流程（三周版）》。

```
storage_v1/
├─ backend/                FastAPI 后端
│  ├─ app/
│  │  ├─ api/routes/       REST 路由（auth、quotes、orders、labels、pickup_points、tracking、alerts）
│  │  ├─ core/             鉴权、日志、错误格式
│  │  ├─ db/  models/  schemas/
│  │  ├─ rating/           模块 1 运价规则引擎
│  │  ├─ shipping/         模块 2 出单幂等
│  │  ├─ carriers/         模块 3 适配层 + 重试降级（colissimo、mondial_relay 做扎实，其余为桩）
│  │  ├─ tracking/         模块 4 轨迹异常判定
│  │  ├─ labels/  imports/  jobs/
│  ├─ mock_services/       Colissimo、Mondial Relay 模拟服务
│  ├─ scripts/             种子数据、导出 openapi、端到端脚本
│  ├─ tests/               unit / integration / contract
│  └─ alembic/versions/    数据库迁移
├─ frontend/               Vue 3 + TS + Vite + Element Plus（第 1 周用 Vite 生成）
├─ api/                    openapi.yaml（由后端代码导出，前端据此生成 TS 客户端）
├─ fixtures/               渠道报文样本、价目表、示例订单
├─ docs/                   stories、adr、retro、data-model.md
├─ deploy/                 docker-compose、Caddyfile
└─ .github/                CI 工作流、PR 模板
```

后端的安装、启动和依赖清单见 [backend/README.md](backend/README.md)；开发规则见 [CLAUDE.md](CLAUDE.md)，变更记录见 [CHANGELOG.md](CHANGELOG.md)。
