# ADR 0005：前后端分离，前端用 Vue 3 + Element Plus

状态：已采纳（2026-12-13）

## 背景
需要一个能演示的管理后台：登录、比价、订单列表与详情、轨迹时间线、异常看板。后台以表格和表单为主，工期里前端只有约 11 小时。

## 决定
- 后端 FastAPI 只提供 JSON 接口；前端 Vue 3 + TypeScript + Vite + Element Plus，Pinia 管登录态，Vue Router 管路由与守卫。
- 接口契约代码优先：FastAPI 生成 OpenAPI，导出到 `api/openapi.yaml` 并提交；前端用 `openapi-typescript` 生成类型，CI 检查导出结果与代码一致。
- 本地开发 Vite 把 `/api` 代理到后端；线上 Caddy 托管前端构建产物并反向代理 `/api`，同域，不需要线上 CORS。
- 鉴权：后台 JWT（只读 / 操作员两种角色），后端校验权限，前端只负责隐藏按钮；商户下单接口用 API Key。

## 备选方案
- 服务端模板（Jinja2 + HTMX）：省一个工程，但“前后端怎么约定、怎么联调”讲不出来。
- React + Ant Design：同样可行；Element Plus 的表格表单开箱即用，中文文档全，Vue 的单文件组件更适合短工期。

## 代价
多一套构建和依赖；接口变更要重新导出契约和生成类型。
