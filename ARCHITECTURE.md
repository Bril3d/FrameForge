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

## Phase 2 Auth, Ownership & Persistence Baseline

- **Authentication (`apps/web`)**: Better Auth with PostgreSQL-backed sessions (`pg` Pool) and the `jwt()` + `nextCookies()` plugins exposing `/api/auth/jwks` and short-lived (15m) EdDSA (`Ed25519`) service JWTs. Next.js Server Components/Actions exchange the session cookie server-side via `auth.api.getToken()` and never expose auth secrets to the browser.
- **Authorization (`services/backend`)**: `JWKSVerifier` validates signature, `alg` allowlist (`EdDSA`, `RS256`, `ES256`), `iss`, `aud`, `exp`, `sub`, and configured scopes via JWKS. Unsigned user ID headers are ignored/rejected.
- **Core Domain Schema (`services/backend/app/infrastructure/models.py`)**: UUID-keyed UTC-timestamped tables for `users` (linked via `auth_user_id`), `projects`, `assets`, `analyses`, `generations`, `builds`, `evaluation_runs`, `jobs`, and `audit_events`, managed via Alembic migrations (`0001_enable_pgvector`, `0002_better_auth_tables`, `0003_core_domain_models`).
- **Ownership Enforcement (`services/backend/app/application/projects.py`)**: Project CRUD queries filter by `owner_id == current_user.id` at the service/query layer and record `AuditEvent` entries in the same transaction.
- **API Contract (`packages/api-client`)**: `export_openapi.py` writes `docs/api/openapi.json` and `pnpm api:generate` generates `packages/api-client/src/schema.d.ts` consumed by `openapi-fetch`.

## Phase 3 Dashboard, Upload UI & Mock Boundary

- **Visual System (`apps/web/src/app/globals.css`)**: Drafting workbench design system (`#F7F7F5` canvas, `#FFFFFF` bordered panels, `#141517` ink, `#0F52BA` blueprint accent) built on shadcn/ui primitives (`base-nova`), Tailwind CSS v4, and TanStack Query (`QueryProvider`).
- **Server-First Routes & Actions**:
  - `/` (`apps/web/src/app/page.tsx`): Server Component rendering the signed-out overview or the authenticated project ledger via `@frameforge/api-client`, paired with client `CreateProjectPanel` and `DeleteProjectButton`.
  - `/projects/[projectId]` (`apps/web/src/app/projects/[projectId]/page.tsx`): UUID-validated Server Component loading project details and mounting `ProjectWorkbench`.
  - `apps/web/src/app/actions/projects.ts`: Zod-validated Server Actions for project create, status update, and delete.
- **Explicit Mock Adapter Boundary (`apps/web/src/lib/adapters/mock-analysis-adapter.ts`)**:
  - Raster intake validation (`validateRasterImageFile`) verifies PNG/JPEG/WebP MIME type, <= 10 MiB byte size, and client-decoded dimensions (`<= 8192px`), rejecting SVG/GIF/empty/oversized files.
  - Because presigned uploads, vision extraction, and job orchestration endpoints are not yet implemented in the backend, upload/analysis/polling calls run strictly behind `UploadAndAnalysisPort` (`mockAnalysisAdapter`), surfacing an explicit Phase 3 mock boundary indicator and bounded retry simulation without silently faking persistence.

## Deferred to Later Phases

Presigned object storage uploads (`assets/upload-intents`), real asset persistence, vision pipeline (OpenCV/PaddleOCR/detector), Gemini `DesignSpec` generation, deterministic React renderer, isolated build runner, LangGraph orchestration, internal MCP server, and evaluation benchmarks.
