# Changelog

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.2.0] - 2026-12-13

### Added
- 运价引擎（模块 1，`app/rating/`）：固定管道（服务范围 → 计费重 → 重量价 → 分区基础价 → 附加费 → 最低收费 → 最后取整到分），金额全程 `Decimal`；重量规则插件 `bands`、`first_additional`；价目表多版本、按 `[valid_from, valid_to)` 选版并校验不重叠；邮编分区（科西嘉 20 开头、海外省 971–976 未覆盖即不可用）。
- `POST /quotes` 比价接口：返回按价格、时效排序的可用渠道（含价格明细）和不可用渠道及原因；支持按渠道、派送方式过滤和 `quote_date` 回溯报价。
- 示例价目表 `fixtures/tariffs/`（Colissimo domicile / point retrait、Mondial Relay point relais / domicile，金额为演示编造）。
- 用户故事 `docs/stories/`、5 篇 ADR `docs/adr/`、`docs/data-model.md`。
- 测试：邮编分区、分档边界 2.999/3.000/3.001、体积重临界、附加费顺序、最低收费、取整、价目表生效日期与接口验收，共 105 个新用例。

### Changed
- `app/config.py` 新增 `TARIFFS_DIR`、`BUSINESS_TIMEZONE`（已加入 `.env.example`）。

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
