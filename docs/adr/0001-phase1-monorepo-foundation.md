# ADR-0001: Phase 1 Monorepo Foundation and Container Base Pinning

- **Status**: Accepted
- **Date**: 2026-12-01

## Context

Phase 1 establishes the `pnpm` + `uv` monorepo and local Docker Compose environment specified in `GEMINI.md` without prematurely scaffolding unimplemented product modules.

During toolchain and registry verification, three environment realities required explicit recording:
1. Upstream `minio/minio` and `minio/mc` images were removed from Docker Hub / anonymous Quay pulls in 2025–2026, while `GEMINI.md` requires MinIO locally and forbids `:latest` base tags.
2. `arq 0.28.0` constrains `redis[hiredis]<6,>=4.2.0`, preventing use of `redis>=6`.
3. Running Docker on Windows with bind-mounted source directories collides with host `.venv` and `node_modules` binaries unless container environments are isolated.

## Decisions

1. **Incremental Phase 1 tree**: Only root configuration, `apps/web`, `packages/api-client` (placeholder), `services/backend` (core, infrastructure, `/api/v1/health`, `/api/v1/ready`, ARQ worker smoke task, Alembic `0001_enable_pgvector`), `infra/docker`, `compose.yaml`, and baseline docs are created in Phase 1.
2. **MinIO image source**: Use the pinned tag `bitnamilegacy/minio:2025.7.23-debian-12-r5` for local S3-compatible MinIO in `compose.yaml` (with `MINIO_DEFAULT_BUCKETS` auto-creation), avoiding `:latest`. Future migration to an actively maintained open-source S3 engine (e.g., RustFS or SeaweedFS) will be proposed in a dedicated ADR if needed.
3. **Python Redis constraint**: Let `uv.lock` pin `redis==5.3.1` as required by `arq==0.28.0`.
4. **Container environment isolation**: Place the backend container virtual environment at `UV_PROJECT_ENVIRONMENT=/opt/venv` and isolate frontend `node_modules` via named Docker volumes in `compose.yaml` so host Windows mounts never corrupt Linux container dependencies.
5. **Next.js 16 Turbopack loader runtime on Windows + Node 24.13**: Configure `turbopack.root` for the pnpm monorepo and `experimental.turbopackPluginRuntimeStrategy: "forceWorkerThreads"` in `apps/web/next.config.ts` to avoid a Windows child-process IPC handshake failure (`evaluate_webpack_loader`) with `@tailwindcss/turbopack`, and use system font stacks instead of `next/font/google` so offline/containerized builds stay reproducible.

## Consequences

- `compose.yaml` runs reliably on Windows and Linux with pinned non-`:latest` images and private data-tier networking.
- Future phases can extend `services/backend/app/` and `packages/api-client/` without reworking the base runtime or lockfile workflow.
