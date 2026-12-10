# syntax=docker/dockerfile:1

FROM node:24.13.1-slim AS base

LABEL org.opencontainers.image.title="frameforge-web" \
      org.opencontainers.image.description="FrameForge AI Next.js dashboard and Better Auth server" \
      org.opencontainers.image.source="https://github.com/bril3d/FrameForge"

ENV PNPM_HOME="/pnpm" \
    PATH="/pnpm:${PATH}" \
    NEXT_TELEMETRY_DISABLED=1

RUN apt-get update && apt-get upgrade -y --no-install-recommends && \
    rm -rf /var/lib/apt/lists/* && \
    corepack enable && corepack prepare pnpm@12.25.1 --activate && \
    mkdir -p /pnpm /app && chown -R node:node /pnpm /app

WORKDIR /app

FROM base AS dev

COPY --chown=node:node package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY --chown=node:node apps/web/package.json apps/web/package.json
COPY --chown=node:node packages/api-client/package.json packages/api-client/package.json

USER node

RUN --mount=type=cache,id=pnpm,target=/pnpm/store,uid=1000,gid=1000 \
    pnpm install --frozen-lockfile

COPY --chown=node:node apps/web apps/web
COPY --chown=node:node packages/api-client packages/api-client

EXPOSE 3000

CMD ["pnpm", "--filter", "web", "dev", "--hostname", "0.0.0.0", "--port", "3000"]

FROM dev AS builder

RUN pnpm --filter web build

FROM base AS prod-deps

COPY --chown=node:node package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY --chown=node:node apps/web/package.json apps/web/package.json
COPY --chown=node:node packages/api-client/package.json packages/api-client/package.json

USER node

RUN --mount=type=cache,id=pnpm,target=/pnpm/store,uid=1000,gid=1000 \
    pnpm install --prod --frozen-lockfile

FROM base AS runtime

ENV NODE_ENV=production \
    PORT=3000 \
    HOSTNAME=0.0.0.0

COPY --link --from=prod-deps --chown=1000:1000 /app/package.json ./package.json
COPY --link --from=prod-deps --chown=1000:1000 /app/pnpm-workspace.yaml ./pnpm-workspace.yaml
COPY --link --from=prod-deps --chown=1000:1000 /app/node_modules ./node_modules
COPY --link --from=prod-deps --chown=1000:1000 /app/apps/web/node_modules ./apps/web/node_modules
COPY --link --from=prod-deps --chown=1000:1000 /app/packages/api-client/node_modules ./packages/api-client/node_modules
COPY --link --from=builder --chown=1000:1000 /app/apps/web/package.json ./apps/web/package.json
COPY --link --from=builder --chown=1000:1000 /app/apps/web/next.config.ts ./apps/web/next.config.ts
COPY --link --from=builder --chown=1000:1000 /app/apps/web/public ./apps/web/public
COPY --link --from=builder --chown=1000:1000 /app/apps/web/.next ./apps/web/.next
COPY --link --from=builder --chown=1000:1000 /app/packages/api-client ./packages/api-client

RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/bin/npm /usr/local/bin/npx

USER node

EXPOSE 3000

HEALTHCHECK --interval=15s --timeout=5s --retries=5 --start-period=20s \
  CMD ["node", "-e", "fetch('http://127.0.0.1:3000').then(r => { if (!r.ok) process.exit(1) }).catch(() => process.exit(1))"]

CMD ["pnpm", "--filter", "web", "start", "--", "--hostname", "0.0.0.0", "--port", "3000"]
