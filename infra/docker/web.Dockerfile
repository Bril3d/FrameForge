# syntax=docker/dockerfile:1

FROM node:24.13.1-slim AS base

ENV PNPM_HOME="/pnpm" \
    PATH="/pnpm:${PATH}" \
    NEXT_TELEMETRY_DISABLED=1

RUN corepack enable && corepack prepare pnpm@12.25.1 --activate

WORKDIR /app

FROM base AS dev

COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY apps/web/package.json apps/web/package.json
COPY packages/api-client/package.json packages/api-client/package.json

RUN --mount=type=cache,id=pnpm,target=/pnpm/store \
    pnpm install --frozen-lockfile

COPY apps/web apps/web
COPY packages/api-client packages/api-client

RUN chown -R node:node /app

USER node

EXPOSE 3000

CMD ["pnpm", "--filter", "web", "dev", "--hostname", "0.0.0.0", "--port", "3000"]

FROM dev AS builder

USER root
RUN pnpm --filter web build

FROM base AS runtime

ENV NODE_ENV=production

COPY --from=builder --chown=node:node /app/package.json ./package.json
COPY --from=builder --chown=node:node /app/pnpm-workspace.yaml ./pnpm-workspace.yaml
COPY --from=builder --chown=node:node /app/node_modules ./node_modules
COPY --from=builder --chown=node:node /app/apps/web ./apps/web
COPY --from=builder --chown=node:node /app/packages/api-client ./packages/api-client

USER node

EXPOSE 3000

CMD ["pnpm", "--filter", "web", "start", "--", "--hostname", "0.0.0.0", "--port", "3000"]
