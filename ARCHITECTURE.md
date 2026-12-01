# FrameForge AI — Architecture Overview

FrameForge AI follows a **modular monolith + asynchronous worker** architecture as defined in [GEMINI.md](GEMINI.md).

## Phase 1 Baseline

- **Frontend (`apps/web`)**: Next.js App Router with React Server Components by default, strict TypeScript, Tailwind CSS v4, and shadcn/ui primitives.
- **API Contract (`packages/api-client`)**: Placeholder package reserved for OpenAPI-generated TypeScript types and client code derived from the FastAPI `/openapi.json` schema.
- **Backend (`services/backend`)**:
  - `app/main.py`: FastAPI application factory with lifespan management for async SQLAlchemy (`asyncpg`) and ARQ Redis pool, CORS middleware, and `X-Request-ID` request correlation.
  - `app/api/`: Versioned REST router mounted at `/api/v1` (`GET /api/v1/health` for liveness, `GET /api/v1/ready` for PostgreSQL/Redis/MinIO readiness).
  - `app/core/`: Typed `pydantic-settings` configuration, structured JSON logging with correlation IDs, and fallback exception handlers.
  - `app/infrastructure/`: Database engine/session factory, Redis/ARQ pool wrapper, and MinIO liveness probe.
  - `app/worker/`: ARQ worker process sharing the backend codebase (`ping` smoke task).
  - `migrations/`: Async Alembic migration environment (`0001_enable_pgvector`).
- **Local Infrastructure (`compose.yaml`)**:
  - `postgres` (`pgvector/pgvector:pg17-bookworm`) — private network, persistent `postgres_data` volume.
  - `redis` (`redis:7.4.7-alpine`) — private network, persistent `redis_data` volume.
  - `minio` (`bitnamilegacy/minio:2025.7.23-debian-12-r5`) — private network, persistent `minio_data` volume.
  - `backend`, `worker`, `web` — only `web` (`127.0.0.1:3000`) and `backend` (`127.0.0.1:8000`) bind to localhost.

## Deferred to Later Phases

Domain entities/migrations, Better Auth + JWKS integration, presigned asset uploads, vision pipeline (OpenCV/PaddleOCR/detector), Gemini `DesignSpec` generation, deterministic React renderer, isolated build runner, LangGraph orchestration, internal MCP server, and evaluation benchmarks.
