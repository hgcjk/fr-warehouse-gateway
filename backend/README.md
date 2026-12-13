# 海外仓尾程网关（Overseas Warehouse Gateway）

当前版本：**0.5.0**（接口契约导出到 `api/openapi.yaml`，GitHub Actions CI；`/health`、`POST /quotes` 比价接口与运价引擎；PostgreSQL 数据模型与首个迁移；快递适配层接口、错误分类与 Colissimo / Mondial Relay 模拟服务）。开发流程见仓库上级目录的 `海外仓尾程网关 · 软件开发流程（三周版）.md`。

以下命令都在 `storage_v1\backend` 目录下执行。

## 环境要求
- Windows 10/11，Python **>= 3.11**（本机实际使用 3.12.9，通过 `py -3.12` 调用）
- 依赖全部装在项目内的 `.venv/`，不装到全局

## 首次搭建（新机器）
```powershell
py -3.12 -m venv .venv
# 用 uv 装包（本机 pip 会卡住）
uv pip install --python .\.venv\Scripts\python.exe -r requirements.lock            # 按锁定版本复现
uv pip install --python .\.venv\Scripts\python.exe -e ".[dev]" --no-deps           # 以可编辑方式装入本项目
Copy-Item .env.example .env
```

## 日常使用
```powershell
# 激活虚拟环境（PowerShell）
.\.venv\Scripts\Activate.ps1
# 若提示“禁止运行脚本”，先执行一次：
# Set-ExecutionPolicy -Scope CurrentUser RemoteSigned

# 启动开发服务器（自动重载）
uvicorn app.main:app --reload
# 打开 http://127.0.0.1:8000/health 或 http://127.0.0.1:8000/docs

# 运行测试与代码检查
pytest
ruff check .
ruff format .

# 接口契约：改了接口后重新导出（CI 用 --check 检查是否一致）
.\.venv\Scripts\python.exe scripts\export_openapi.py

# 数据库迁移（有模型后使用）
alembic revision --autogenerate -m "说明"
alembic upgrade head
```

## 目录结构
```
app/            应用代码（main.py 入口、config.py 配置）
tests/          pytest 测试
alembic/        数据库迁移脚本（versions/ 下暂为空）
pyproject.toml  项目元数据与依赖声明（写下限）
requirements.lock  实际安装版本的完整锁定清单
```

## 依赖清单
`pyproject.toml` 只写版本下限，下表为 `.venv` 中**实际安装的版本**（2026-12-13）。

| 分组 | 库 | 用途 | 安装版本 |
|---|---|---|---|
| Web 与配置 | fastapi | Web 框架，提供 REST API 与自动文档 | 0.168.0 |
| Web 与配置 | uvicorn[standard] | ASGI 服务器，本地运行与部署 | 0.56.0 |
| Web 与配置 | pydantic-settings | 从环境变量 / `.env` 读取配置 | 2.16.4 |
| Web 与配置 | python-multipart | 解析表单与文件上传（CSV/JSON 导入） | 0.0.34 |
| 数据库与迁移 | sqlalchemy | ORM 与数据库访问 | 2.1.10 |
| 数据库与迁移 | alembic | 数据库结构迁移 | 1.20.1 |
| 数据库与迁移 | psycopg[binary] | PostgreSQL 驱动（含预编译二进制） | 3.3.10 |
| 缓存与定时任务 | redis | Redis 客户端（缓存、限流、幂等） | 8.2.0 |
| 缓存与定时任务 | apscheduler | 定时任务（轨迹轮询、对账等） | 3.11.3 |
| 面单与导出 | reportlab | 生成面单 PDF | 5.1.3 |
| 面单与导出 | python-barcode[images] | 生成条码（含 PNG 图片输出） | 0.16.1 |
| 面单与导出 | pillow | 图片处理（条码、Logo） | 13.0.0 |
| 面单与导出 | openpyxl | 账单导出 Excel | 3.1.5 |
| 面单与导出 | jinja2 | 模板渲染（账单、通知） | 3.1.6 |
| 请求 | httpx | 调用承运商 API 的 HTTP 客户端 | 0.29.0 |
| 测试与规范（dev） | pytest | 单元 / 接口测试 | 9.2.0 |
| 测试与规范（dev） | pytest-asyncio | 异步测试支持 | 1.5.0 |
| 测试与规范（dev） | ruff | 代码检查与格式化 | 0.17.7 |
| 测试与规范（dev） | pyyaml | 导出 `api/openapi.yaml`（`scripts/export_openapi.py`） | 6.0.4 |

间接依赖（pydantic、starlette 等）的版本见 `requirements.lock`。

## 模拟快递服务
v1 出单对接本地模拟服务（报文格式按公开文档，见 `../fixtures/carriers/`）：
```powershell
uvicorn mock_services.colissimo:app --port 8081
uvicorn mock_services.mondial_relay:app --port 8082
```
模拟服务的合同号 / 品牌 / 私钥读环境变量 `COLISSIMO_CONTRACT_NUMBER`、`COLISSIMO_PASSWORD`、`MONDIAL_RELAY_ENSEIGNE`、`MONDIAL_RELAY_PRIVATE_KEY`，与 `.env` 里后端用的值保持一致即可。
参考号后缀可触发故障场景：`-SIM500`、`-SIM429`、`-SIMTIMEOUT`（已出单但超时），Mondial Relay 另有 `-SIM99`、`-SIM80`。

## 数据库（PostgreSQL，见 docs/adr/0001）
本地用 Docker 起 PostgreSQL 17（需先打开 Docker Desktop）：
```powershell
docker compose -f ..\deploy\docker-compose.yml up -d --wait   # 库 warehouse，另建测试库 warehouse_test
.\.venv\Scripts\alembic.exe upgrade head                       # 建表
docker compose -f ..\deploy\docker-compose.yml down             # 用完关掉（数据保留在卷 pgdata 里）
```
连接串在 `.env` 的 `DATABASE_URL` / `TEST_DATABASE_URL`。打了 `pg` 标记的测试连 `TEST_DATABASE_URL`，每次测试会话先清空该库再跑全部迁移；连不上时这些测试会跳过并说明原因（CI 里必跑）。

Redis 服务尚未安装，目前也没有代码用到它。
