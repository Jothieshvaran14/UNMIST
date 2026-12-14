# syntax=docker/dockerfile:1.7
# Unmist frontend image: production static build served by unprivileged nginx,
# with the API reverse-proxied on the same origin (no CORS, no dev server).
#
# Build from the repository root:
#   docker build -f docker/frontend.Dockerfile -t unmist-frontend .

FROM node:24-alpine AS build

WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY frontend/ ./

# Empty means "same origin": nginx proxies /api to the backend. Set only when
# the API is served from a different origin (and extend the CSP accordingly).
ARG VITE_API_BASE_URL=""
ARG VITE_API_TIMEOUT_MS=""
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL \
    VITE_API_TIMEOUT_MS=$VITE_API_TIMEOUT_MS

RUN npm run build


FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime

COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

USER 101
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/"]

CMD ["nginx", "-g", "daemon off;"]
