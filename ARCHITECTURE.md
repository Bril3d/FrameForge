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

## Phase 4 Object Storage, Image Intake & Durable Async Jobs

- **Object Storage Abstraction (`services/backend/app/infrastructure/storage.py`)**: `ObjectStoragePort` implemented by `S3ObjectStorage` (Boto3 SigV4, configurable path/virtual addressing for MinIO locally and Cloudflare R2 in production). Uses separate raw (`uploads/...`) and normalized (`normalized/...`) object-key prefixes validated by `validate_object_key`.
- **Streaming Raster Intake & Normalization (`services/backend/app/vision/normalize.py`, `services/backend/app/application/assets.py`)**:
  - `POST /api/v1/assets/upload-intents` issues short-lived presigned PUT URLs (`<= 300s`) scoped to an owned project and bounded byte limit.
  - `POST /api/v1/assets/{asset_id}/complete` verifies object metadata (`head_object`), streams raw bytes in chunks to a temporary file (`max_bytes` enforced mid-stream), decodes via Pillow in a worker thread, rejects SVG/animated/malformed/oversized uploads, transposes EXIF orientation, strips EXIF/ICC metadata into an immutable PNG, records SHA-256 checksums, and returns short-lived presigned GET preview URLs.
- **Transactional Outbox & Idempotent Worker (`services/backend/app/application/jobs.py`, `services/backend/app/application/outbox.py`, `services/backend/app/worker/tasks.py`)**:
  - `POST /api/v1/projects/{project_id}/jobs/demo` commits `Job`, `OutboxEvent`, and `AuditEvent` in one PostgreSQL transaction (`0004_phase4_assets_jobs_outbox`), honoring `Idempotency-Key`.
  - Worker `cron:dispatch_outbox_cron` claims pending outbox rows via `SELECT ... FOR UPDATE SKIP LOCKED` and enqueues unique `_job_id=f"job:{job_id}"` tasks to ARQ; `run_demo_job` guards against duplicate delivery in PostgreSQL and enforces bounded retries.
- **Dashboard Integration (`apps/web/src/app/api/...`, `apps/web/src/components/workbench/project-workbench.tsx`)**: Authenticated Next.js Route Handlers broker upload intents, completion, and live `GET /api/v1/jobs/{job_id}` polling via `@frameforge/api-client` and TanStack Query while keeping Better Auth tokens and storage keys server-side.

## Phase 5 Vision Engine Baseline

- **Provider-Neutral Vision Interfaces (`services/backend/app/vision/interfaces.py`)**: Defines `OCRProviderPort` and `RegionDetectorPort`, composing `normalized image -> OCR -> region/layout observations -> VisionAnalysisBundle` (`services/backend/app/vision/pipeline.py`).
- **OpenCV & PaddleOCR Adapters (`services/backend/app/vision/cv_utils.py`, `ocr.py`, `detector.py`)**:
  - `PaddleOCRAdapter` runs `PaddleOCR` (`PP-OCRv6_en`, `enable_mkldnn=False`) inside `asyncio.to_thread` inside the ARQ worker (`run_vision_analysis_job`), preserving normalized `0..1` coordinates, confidence, reading order, and provenance.
  - `HeuristicGeometryDetector` extracts OpenCV Canny contours and spatial OCR clusters separately from tentative semantic UI role guesses (`semantic_interpretations`), while `CustomYOLOUIDetectorStub` explicitly refuses generic COCO weights (`docs/vision-yolo-dataset-plan.md`).
- **Async Analysis Endpoints (`services/backend/app/api/analyses.py`, `0005_phase5_analysis_metadata`)**: `POST /api/v1/projects/{project_id}/analyses` atomically commits `Analysis`, `Job`, `OutboxEvent`, and `AuditEvent`; `GET /api/v1/analyses/{analysis_id}` and `/projects/{project_id}/analyses` enforce project ownership and record `runtime_versions` and `duration_ms`.
- **Evaluation Harness (`evals/`, `docs/benchmark/phase5-vision-baseline.md`)**: Benchmarks `contour_only_no_ocr` vs `paddleocr_ppocrv6_cv_heuristic` on 6 self-authored MIT Chromium-rendered UI captures.

## Deferred to Later Phases

Gemini `DesignSpec` generation, deterministic React renderer, isolated build runner, LangGraph orchestration, internal MCP server, and trained custom UI YOLO detector.
