# deploy

## 本地开发服务

- `docker-compose.yml`：PostgreSQL 17（`postgres/init/` 里建测试库）和 Redis。启动：`docker compose -f deploy/docker-compose.yml up -d --wait`

## 线上形态（Docker + Caddy）

`docker-compose.prod.yml` 起同一套线上拓扑：Caddy 托管前端构建产物并反代 `/api/*`，后端、三个模拟快递服务、PostgreSQL、Redis 都在私有 compose 网络里，只有 Caddy 暴露 80/443。

### 本地试跑

1. 准备环境文件（只改这一份，api、postgres 和模拟服务共用）：

   ```sh
   cp backend/.env.prod.example backend/.env.prod
   # 至少改 JWT_SECRET、POSTGRES_PASSWORD，并让 DATABASE_URL 里的密码与 POSTGRES_PASSWORD 一致
   ```

2. 用 `:80` 作为站点地址（不开 HTTPS）：

   ```sh
   SITE_ADDRESS=:80 docker compose -f deploy/docker-compose.prod.yml up --build
   ```

   PowerShell：

   ```powershell
   $env:SITE_ADDRESS = ":80"
   docker compose -f deploy/docker-compose.prod.yml up --build
   ```

3. 打开 `http://localhost/`；`http://localhost/api/health` 应返回后端健康检查。首次启动时
   `entrypoint.sh` 会执行迁移，`SEED_ON_START=true` 且订单表为空时导入演示数据并出 4 单。
   每天 `DEMO_RESET_HOUR`（默认 4 点，Europe/Paris）重置演示数据。

构建镜像名可用 `API_IMAGE` / `WEB_IMAGE` 覆盖，默认 `storage_v1-api:local`、`storage_v1-web:local`。
`docker-compose.prod.yml` 同时保留了 `build:` 段，本地不用先手动 build。

### 服务器准备

- 安装 Docker Engine 和 Compose 插件，放行 80/443 入站。
- 把仓库放到服务器（或只放 `deploy/`、`backend/`、`frontend/`、`fixtures/` 并保留相对路径）。
- 创建 `backend/.env.prod`：从 `backend/.env.prod.example` 复制，替换所有 `change-me` 占位符。
  `POSTGRES_PASSWORD` 必须和 `DATABASE_URL` 中的密码一致；`JWT_SECRET` 用随机长串
  （例如 `openssl rand -hex 32`）。保留 `ENABLE_SCHEDULER=true`、`DEMO_DAILY_RESET=true`、
  `LOG_JSON=true`、`SEED_ON_START=true`。
- 把域名的 A/AAAA 记录指向服务器；Caddy 用 `SITE_ADDRESS=<域名>` 自动申请和续期证书，
  证书保存在 `caddy_data` 卷里。上线：

  ```sh
  SITE_ADDRESS=warehouse.example.com docker compose -f deploy/docker-compose.prod.yml up -d --build
  ```

- 数据保存在 `pgdata` 卷；删除它等于清空数据库。`backend/.env.prod` 不要提交到版本库。
- 若把模拟服务换成真实渠道，修改 `backend/.env.prod` 里的 `*_BASE_URL` 和凭证，
  并相应调整 `api` 的 `environment` 覆盖（compose 里现在指向模拟服务容器名）。
