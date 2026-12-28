# Static SPA bundle served by nginx. Sits behind the same External
# HTTPS LB + IAP as the api in the cloud deploy; routes prefixed with
# /v1/ and /healthz go to api, everything else lands here.

# ---- builder ----
FROM node:22-alpine AS builder

# Corepack ships with Node 22; pnpm is the workspace's package manager.
RUN corepack enable && corepack prepare pnpm@12.30.1 --activate

WORKDIR /workspace

# Copy lockfile + workspace manifests first to maximize cache hits on
# dependency installs. Only the JS workspace pieces are needed.
COPY pnpm-workspace.yaml pnpm-lock.yaml package.json turbo.json ./
COPY apps/web/package.json apps/web/
COPY packages/ui/package.json packages/ui/
COPY packages/tsconfig/package.json packages/tsconfig/
COPY packages/eslint-config/package.json packages/eslint-config/

RUN pnpm install --frozen-lockfile --filter=@tride/web...

# Now copy sources + build.
COPY apps/web apps/web
COPY packages packages

# The docs of the published images. Local development uses its own docs server.
ARG DOCS_URL=https://serhiinkh.github.io/tride/docs
ENV DOCS_URL=${DOCS_URL}

RUN pnpm --filter=@tride/web build

# ---- runtime ----
FROM nginx:alpine

# SPA fallback config (history-mode router).
COPY apps/web/nginx.conf /etc/nginx/conf.d/default.conf

# Vite output directory.
COPY --from=builder /workspace/apps/web/dist /usr/share/nginx/html

# Cloud Run injects PORT (default 8080). nginx default config listens
# on 80 — substituted at start time via envsubst.
ENV PORT=8080
EXPOSE 8080

CMD ["nginx", "-g", "daemon off;"]
