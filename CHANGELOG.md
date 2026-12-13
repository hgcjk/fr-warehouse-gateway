# Changelog

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.1.1] - 2026-12-13

### Changed
- 仓库结构改为前后端分离：git 仓库根移到 `storage_v1/`，后端骨架 v0.1.0（`app/`、`tests/`、`alembic/`、`alembic.ini`、`pyproject.toml`、`requirements.lock`、`.env`、`.env.example`）并入 `storage_v1/backend/`，与已有占位结构合并；`CLAUDE.md`、`CHANGELOG.md`、`.gitignore` 放在仓库根。
- `.venv` 改到 `storage_v1/backend/.venv`，用 `py -3.12`（3.12.9）重建，按 `requirements.lock` 用 uv 安装，依赖版本不变。
- 装包与导出锁定文件改用 `uv pip`（本机 pip 会卡住）。

### Removed
- 原根目录的旧骨架和旧 `.venv`（开发流程文档仍在上级目录）。

## [0.1.0] - 2026-12-13

### Added
- 项目骨架：`pyproject.toml`、`.venv`（Python 3.12.9）、`requirements.lock`。
- `app/main.py`：`GET /health` 健康检查接口；`app/config.py`：基于 pydantic-settings 读取 `.env`。
- Alembic 初始化（`alembic/`，暂无迁移脚本）。
- `tests/test_health.py`。
- README、CLAUDE.md、.env.example、.gitignore。
