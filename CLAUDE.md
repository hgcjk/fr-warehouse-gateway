# CLAUDE.md — 海外仓尾程网关 开发规则

## 环境
- 仓库根是 `storage_v1/`：后端在 `backend/`，前端在 `frontend/`。下面的后端命令都在 `backend/` 目录下执行。
- Python >= 3.11，后端虚拟环境在 `backend/.venv/`（当前 3.12.9）。不要往全局 Python 装包。
- 所有命令用 `.venv` 里的解释器：`.\.venv\Scripts\python.exe -m ...`。
- 装包用 uv（本机 pip 会卡住）：`uv pip install --python .\.venv\Scripts\python.exe ...`。
- 依赖声明在 `pyproject.toml`：运行依赖写在 `[project].dependencies`，开发工具（pytest、pytest-asyncio、ruff）写在 `[project.optional-dependencies].dev`。依赖只写下限，实际版本由 `requirements.lock` 锁定。

## 每次改动必须同步（缺一项不算完成）
新增功能、增删依赖或升级版本时，同一次提交里必须：

1. **`pyproject.toml` 版本号**：按语义化版本升级 `version`（新功能升 minor，修复升 patch，不兼容改动升 major），并同步 `app/__init__.py` 的 `__version__`。
2. **`README.md` 依赖清单**：依赖表格里的库名、用途、实际安装版本与 `.venv` 一致。
3. **`requirements.lock`**：增删或升级依赖后重新导出：
   `uv pip freeze --python .\.venv\Scripts\python.exe --exclude-editable > requirements.lock`
4. **Alembic 迁移脚本**：改了数据库模型就生成迁移：
   `.\.venv\Scripts\alembic.exe revision --autogenerate -m "说明"`，检查生成的脚本后再 `alembic upgrade head`。
5. **`CHANGELOG.md`**：在对应版本下写明 Added / Changed / Fixed / Removed。
6. **测试全部通过**：`.\.venv\Scripts\python.exe -m pytest` 必须全绿；`.\.venv\Scripts\ruff.exe check .` 无报错。新功能要带测试，放在 `tests/`。

## 约定
- 配置一律走 `app/config.py`（pydantic-settings，读 `.env`），不要在代码里写死连接串或密钥；新配置项同时加到 `.env.example`。
- 不要提交 `.env`、`*.db`、`.venv/`。
