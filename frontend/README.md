# frontend

Vue 3 + TypeScript + Vite + Element Plus，Pinia 管状态，Vue Router 路由。第 1 周用 `npm create vite@latest` 在本目录生成工程（选 “Ignore files and continue”），再按下面的目录放代码：

```
src/
├─ api/          由 api/openapi.yaml 生成的 TS 类型和请求客户端 + 拦截器
├─ layouts/      后台布局（侧栏 + 顶栏）
├─ views/        login、quotes、orders（列表 / 详情）、alerts
├─ components/   轨迹时间线等复用组件
├─ router/       路由与守卫（按角色）
└─ stores/       Pinia（登录态、用户角色）
```

开发时 Vite 把 `/api` 代理到后端；上线由 Caddy 托管构建产物并反向代理 `/api`，同域部署。
