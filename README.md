# FrameForge AI

FrameForge AI reconstructs an editable, responsive React + TypeScript + Tailwind page from a user-provided UI screenshot or design reference.

> **Current status**: Phase 10 complete (Production hardening with multi-stage non-root Dockerfiles, Caddy HTTPS reverse proxy, `compose.prod.yaml` internal network segmentation, encrypted R2 backup/restore scripts, GitHub Actions CI/CD security scans, EU VPS deployment runbook, and focused security review; building on Phase 9 MLflow/DVC evaluation tracking and `/evaluations` dashboard, Phase 8 LangGraph + MCP server, and Phase 7 sandboxed builds/previews/exports).

## Repository layout

- `apps/web/` — Next.js App Router dashboard, Better Auth UI, and project workbench (React 19, TypeScript, Tailwind CSS v4, shadcn/ui, TanStack Query, Playwright E2E).
- `services/backend/` — Python 3.12 FastAPI modular monolith + isolated preview artifact host (`app/preview/host.py`) + ARQ worker + Alembic migrations (`uv`).
- `build-runner/` — Trusted build controller (`run-build.mjs` & policy docs) driving `infra/docker/build-sandbox.Dockerfile`.
- `packages/api-client/` — OpenAPI-generated TypeScript types and typed `openapi-fetch` client derived from `docs/api/openapi.json`.
- `templates/react-page/` — Fixed React 19 + TypeScript + Tailwind v4 template with pinned lockfile and allowlisted UI component registry (`Page`, `Section`, `Container`, `Stack`, `Grid`, `Navbar`, `Hero`, `Card`, `Text`, `Button`, `Image`, `Input`, `Badge`, `Divider`, `Footer`).
- `evals/` — Benchmark datasets (`phase5_ui_baseline`, `phase9_ui_eval`) and reproducible evaluation scripts (`run_phase5_benchmark.py`, `run_phase9_eval.py`).
- `infra/` — Multi-stage Dockerfiles (`infra/docker/`), Caddy reverse proxy (`infra/caddy/Caddyfile`), and encrypted R2 backup/restore & monitoring scripts (`infra/scripts/`).
- `compose.yaml` / `compose.prod.yaml` — Local development stack and hardened production deployment configuration.
- `docs/deployment/` & `docs/security/` — EU single-VPS runbook (`eu-vps-runbook.md`) and security reviews (`phase7-threat-model.md`, `phase10-security-review.md`).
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

## End-to-End Workflow Showcase (Playwright Capture)

Captured live against the running FrameForge stack (`PaddleOCR` + `OpenCV` -> `Gemini 2.5 Flash` `DesignSpec v1.0` -> `frameforge-build-sandbox:1.0` isolated Vite/React build -> sandboxed preview host -> `/evaluations`) from a desktop hero section reference screenshot:

### 1. Screenshot Intake, MinIO Upload, & Vision Bounding-Box Overlay
Presigned upload to MinIO, server-side EXIF stripping + SHA-256 checksum verification, and normalized bounding boxes overlaid on the uploaded screenshot (`26` OCR blocks and `41` geometric regions extracted asynchronously by the ARQ worker):

![Workspace intake and Vision overlay](docs/screenshots/01-workspace-and-vision-overlay.png)

### 2. OCR Reading-Order & Heuristic Region Observations
Normalized `0..1` coordinates, confidence scores, and separated heuristic role candidates recorded with exact runtime/package versions:

![Vision OCR observations and region candidates](docs/screenshots/02-vision-ocr-and-regions.png)

### 3. Live Gemini DesignSpec Generation, Isolated Docker Build, Sandboxed Preview & Safe ZIP Export
Schema-validated `DesignSpec v1` synthesized by `gemini-2.5-flash` (`0` repairs), compiled inside a networkless `--read-only --cap-drop ALL` sandbox container (`docker_isolated`), exported as a validated 10-file ZIP archive (`115,950` bytes), and rendered inside `<iframe sandbox="allow-scripts">` from an isolated origin:

![Gemini DesignSpec, Docker sandbox build, and isolated preview workbench](docs/screenshots/03-gemini-build-preview-workbench.png)

### 4. Reconstructed Responsive React + Tailwind Output (Isolated Preview Origin)
Rendered `Navbar`, `Hero`, 3-column `Grid` (`Card` items), and `Footer` built deterministically from allowlisted components:

![Reconstructed React preview on isolated origin](docs/screenshots/04-reconstructed-react-preview.png)

### 5. Reproducible Evaluation & MLflow Experiment Comparison
Side-by-side baseline vs enhanced evaluation telemetry (`/evaluations`) backed by MLflow runs and cross-split leakage checks:

![Evaluation run comparisons dashboard](docs/screenshots/05-evaluations-dashboard.png)
