# syntax=docker/dockerfile:1.7
FROM node:24.23.0-alpine AS build
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY apps/web ./
RUN npm run build

FROM caddy:2.11.9-alpine
RUN apk upgrade --no-cache
COPY deploy/caddy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /web/dist /srv
