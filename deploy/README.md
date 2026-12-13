# deploy

- `docker-compose.yml`：本地服务。目前只有 PostgreSQL 17（`postgres/init/` 里建测试库）；后端和模拟快递服务容器化后加进来。启动：`docker compose -f deploy/docker-compose.yml up -d --wait`
- `Caddyfile`：线上托管前端构建产物，反向代理 `/api`，自动 HTTPS（第 3 周）
