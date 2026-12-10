# syntax=docker/dockerfile:1

FROM node:24.13.1-slim AS runtime

LABEL org.opencontainers.image.title="frameforge-build-sandbox" \
      org.opencontainers.image.description="Unprivileged no-network container for isolated generated React template compilation" \
      org.opencontainers.image.source="https://github.com/bril3d/FrameForge"

WORKDIR /opt/template

RUN apt-get update && apt-get upgrade -y --no-install-recommends && \
    rm -rf /var/lib/apt/lists/*

# Install fixed template dependencies at image build time ONLY with scripts disabled.
COPY templates/react-page/package.json templates/react-page/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    npm ci --ignore-scripts --no-audit --no-fund && \
    rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack \
           /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack

COPY templates/react-page/tsconfig.json ./
COPY templates/react-page/vite.config.ts ./
COPY templates/react-page/index.html ./
COPY templates/react-page/src ./src

RUN chmod -R a+rX /opt/template && \
    mkdir -p /workspace/src_in /workspace/dist_out && \
    chown 65534:65534 /workspace /workspace/src_in /workspace/dist_out

COPY --link build-runner/run-build.mjs /opt/run-build.mjs
RUN chmod a+rX /opt/run-build.mjs

USER 65534:65534

ENTRYPOINT ["node", "/opt/run-build.mjs"]
