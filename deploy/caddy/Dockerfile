# Frontend build + Caddy image. Build from the repository root:
#   docker build -f deploy/caddy/Dockerfile -t storage_v1-web:local .
FROM node:22-alpine AS frontend

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM caddy:2-alpine

COPY --from=frontend /app/frontend/dist /srv
COPY deploy/Caddyfile /etc/caddy/Caddyfile

EXPOSE 80 443
