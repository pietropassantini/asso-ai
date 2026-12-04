# Arena UI: Angular production build served by unprivileged nginx.
# Build from the repository root:  docker build -f infra/docker/web.Dockerfile -t asso-web:local .
FROM node:24-slim AS build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/angular.json web/tsconfig.json web/tsconfig.app.json web/tsconfig.spec.json ./
COPY web/public ./public
COPY web/src ./src
RUN npm run build:prod

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY infra/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist/asso-arena/browser /usr/share/nginx/html
USER 101
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=4s --retries=4 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
