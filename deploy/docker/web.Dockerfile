# syntax=docker/dockerfile:1.7
FROM node:24.23.0-alpine AS build
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY apps/web ./
RUN npm run build

# Caddy from source with the modules of deploy/docker/caddy and the build tags of the official
# release, so that Go and module fixes do not wait for a Caddy release.
FROM golang:1.27.5-alpine AS go
ENV CGO_ENABLED=0 GOTOOLCHAIN=local
WORKDIR /src
COPY deploy/docker/caddy caddy/
COPY deploy/docker/healthcheck healthcheck/
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    test -z "$(gofmt -l .)" \
    && cd /src/healthcheck && go vet ./... \
    && go build -trimpath -ldflags="-s -w" -o /out/healthcheck . \
    && cd /src/caddy \
    && go build -trimpath -ldflags="-s -w" -tags nobadger,nomysql,nopgx -o /out/caddy .

FROM go AS assemble
COPY deploy/caddy/Caddyfile LICENSE third_party/notices/web.txt /files/
COPY --from=build /web/dist /files/srv
RUN install -D -m 0755 /out/caddy /rootfs/usr/bin/caddy \
    && install -D -m 0755 /out/healthcheck /rootfs/usr/bin/healthcheck \
    && install -D -m 0644 /files/Caddyfile /rootfs/etc/caddy/Caddyfile \
    && install -D -m 0644 /files/LICENSE /rootfs/usr/share/doc/framevory/LICENSE \
    && install -m 0644 /files/web.txt /rootfs/usr/share/doc/framevory/third-party-notices.txt \
    && cp -R /files/srv /rootfs/srv \
    && chmod -R u=rwX,go=rX /rootfs/srv \
    && install -d -m 0755 /rootfs/config /rootfs/data

FROM gcr.io/distroless/static-debian13:latest@sha256:4c2cd1dee442c9a99924a378c7c126fac8fef14771579ef567c3f2bdd7a5122a
COPY --from=assemble /rootfs/ /
ENV XDG_CONFIG_HOME=/config \
    XDG_DATA_HOME=/data
WORKDIR /srv
EXPOSE 80 443 443/udp
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
