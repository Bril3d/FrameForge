# FrameForge AI

FrameForge AI reconstructs an editable, responsive React + TypeScript + Tailwind page from a user-provided UI screenshot or design reference.

> **Current status**: Phase 8 (Explicit typed LangGraph workflow in `app/workflows/` with PostgreSQL checkpoints, bounded retries/repairs, approval interrupts, and cancellation; internal project-scoped FrameForge MCP server in `app/mcp/server.py` using official `mcp` Python SDK with JWT/scope/ownership validation and audit trail; plus Phase 7 build sandbox, isolated preview origin, and safe ZIP export).

## Repository layout

- `apps/web/` — Next.js App Router dashboard, Better Auth UI, and project workbench (React 19, TypeScript, Tailwind CSS v4, shadcn/ui, TanStack Query, Playwright E2E).
- `services/backend/` — Python 3.12 FastAPI modular monolith + isolated preview artifact host (`app/preview/host.py`) + ARQ worker + Alembic migrations (`uv`).
- `build-runner/` — Trusted build controller (`run-build.mjs` & policy docs) driving `infra/docker/build-sandbox.Dockerfile`.
- `packages/api-client/` — OpenAPI-generated TypeScript types and typed `openapi-fetch` client derived from `docs/api/openapi.json`.
- `templates/react-page/` — Fixed React 19 + TypeScript + Tailwind v4 template with pinned lockfile and allowlisted UI component registry (`Page`, `Section`, `Container`, `Stack`, `Grid`, `Navbar`, `Hero`, `Card`, `Text`, `Button`, `Image`, `Input`, `Badge`, `Divider`, `Footer`).
- `evals/` — Benchmark datasets (`phase5_ui_baseline`) and evaluation scripts (`run_phase5_benchmark.py`).
- `infra/docker/` — Multi-stage Dockerfiles for backend/worker and web.
- `compose.yaml` — Local development stack (`postgres` with `pgvector`, `redis`, `minio`, `backend`, `worker`, `web`).
- `docs/adr/` — Architecture Decision Records.

## Prerequisites (Windows PowerShell)

- **Git** (`2.40+`)
- **Node.js** (`20.9+`, tested on `v24.13.1`) and **pnpm** (`12.x`)
- **Python** (`3.11+`, tested on `3.12.10`) and **uv** (`0.13+`)
- **Docker Desktop** with Compose v2/v5 (`docker compose`)

## Quick start (one-command Compose stack)

1. Create your local `.env` file from the template (never commit `.env`):

```powershell
Copy-Item .env.example .env
```

2. Start the entire local development stack (requires Docker Desktop running; add `-V` / `--renew-anon-volumes` after dependency updates):

```powershell
docker compose up -d --build
```

3. Run database migrations (enables `pgvector`):

```powershell
docker compose exec backend alembic upgrade head
```

4. Verify endpoints:
- Web dashboard: `http://127.0.0.1:3000`
- Backend liveness: `http://127.0.0.1:8000/api/v1/health`
- Backend readiness (checks PostgreSQL, Redis, and MinIO): `http://127.0.0.1:8000/api/v1/ready`
- OpenAPI docs: `http://127.0.0.1:8000/docs`

> `postgres`, `redis`, and `minio` are attached only to the private `frameforge_internal` Compose network and are not published to public interfaces.

5. Stop the stack:

```powershell
docker compose down
```

## Local non-container development & checks (Windows PowerShell)

### OpenAPI client generation

```powershell
services\backend\.venv\Scripts\python.exe services/backend/scripts/export_openapi.py
pnpm api:generate
```

### Frontend (`apps/web` + `packages/api-client`)

```powershell
pnpm install
pnpm lint
pnpm typecheck
pnpm build
pnpm --filter web exec playwright test
```

### Backend & Worker (`services/backend`)

```powershell
uv sync --project services/backend
uv run --project services/backend --no-sync ruff format --check services/backend
uv run --project services/backend --no-sync ruff check services/backend
services\backend\.venv\Scripts\python.exe -m pytest services/backend -v
```
