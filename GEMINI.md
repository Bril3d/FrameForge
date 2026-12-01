# FrameForge AI — Gemini Project Instructions

> This file is the source of truth for Antigravity/Gemini when working in this repository. Read it before planning or changing code. If an implementation choice conflicts with this file, explain the conflict and propose a small ADR before changing the architecture.

## 1. Product definition

FrameForge AI reconstructs a responsive React application from a user-provided UI screenshot or design reference.

The MVP takes **one desktop/mobile screenshot and produces one editable, responsive React + TypeScript + Tailwind page**, with a preview and ZIP export. It is not a general-purpose autonomous coding agent and it must not execute arbitrary model-generated code.

Core workflow:

1. User creates a project and uploads an image.
2. The application validates and normalizes the image.
3. The Vision Engine extracts text, regions, geometry, visual hierarchy and candidate UI components.
4. The Design Intelligence layer converts the observations into a strict, versioned `DesignSpec`.
5. Gemini helps infer semantic intent and missing component properties, returning schema-constrained JSON—not arbitrary source code.
6. A deterministic renderer maps the validated `DesignSpec` to an allowlisted React component library and fixed project template.
7. A restricted build runner compiles the generated project in an isolated container.
8. Playwright checks the preview; image comparison and accessibility checks produce evaluation results.
9. The user can request refinements, inspect versions, preview the result and export a ZIP.

Non-goals for the first MVP: arbitrary full-stack app generation, arbitrary package installation, arbitrary shell execution, public Figma plugin, multi-tenant enterprise billing, multi-page website generation, user-provided source-code execution and production GPU hosting.

## 2. Engineering objectives

Prioritize, in this order:

1. Correctness and reproducibility.
2. Security and isolation.
3. Good visual reconstruction quality backed by measurements.
4. Fast perceived response through asynchronous jobs and progress updates.
5. Low operating cost and simple deployment.
6. Maintainability and clear documentation.

Do not claim that a model or generated UI is accurate without benchmark evidence. Record baselines and actual metrics.

## 3. Locked architectural decisions

Use a **modular monolith plus asynchronous workers**, not microservices for every domain.

### Frontend
- Next.js App Router, React and TypeScript.
- Tailwind CSS and shadcn/ui for application UI primitives.
- TanStack Query for server state and job polling.
- React Hook Form + Zod for form validation where useful.
- Use Server Components by default; add Client Components only for real interactions.
- Keep the FrameForge dashboard design system separate from the generated-app component registry.

### Backend and AI
- Python 3.11+; use `uv` for dependency/environment management.
- FastAPI, Pydantic v2, SQLAlchemy 2 async and Alembic.
- PostgreSQL as the primary database; pgvector for embeddings when retrieval is introduced.
- Redis for queue/cache; ARQ for lightweight async background jobs.
- Worker processes share the backend domain/application package; they are separate processes, not separate business microservices.
- Gemini via the official `google-genai` Python SDK. Keep model IDs configurable through environment variables; do not hardcode preview model IDs in application logic.
- LangGraph for explicit stateful workflow orchestration and bounded repair loops.
- Official Python MCP SDK for the FrameForge internal MCP server.
- OpenCV + Pillow for image normalization and image-processing utilities.
- PaddleOCR as the OCR adapter; keep the OCR provider behind an interface so a lighter alternative can be benchmarked.
- YOLO is a **custom UI-element detector**, not an assumed out-of-the-box UI detector. Do not use a generic COCO model and claim it detects buttons/cards. Establish an annotated UI dataset and baseline before fine-tuning.
- ONNX Runtime may be used for optimized CPU inference after measuring the PyTorch baseline.
- MLflow for experiment tracking; DVC for versioned training/evaluation datasets.

### Generation strategy
- The canonical AI output is a versioned Pydantic `DesignSpec` JSON document.
- Validate every model response before rendering.
- Build the generated React project using deterministic templates and an allowlisted component registry.
- Start with a deliberately small component catalog: `Page`, `Section`, `Container`, `Stack`, `Grid`, `Navbar`, `Hero`, `Card`, `Text`, `Button`, `Image`, `Input`, `Badge`, `Divider` and `Footer`.
- Component properties must be typed and allowlisted. Prefer design tokens over arbitrary CSS.
- Do not use `dangerouslySetInnerHTML`, `eval`, `Function`, arbitrary imports, arbitrary event handlers, model-supplied scripts or arbitrary shell commands.
- Validate links and image sources. Permit only safe URL schemes and approved asset references.
- Generated source must be versioned and immutable. A refinement creates a new version; it does not silently overwrite the previous output.

### Jobs and storage
- User-facing requests create a durable Job row and an outbox event in the same PostgreSQL transaction. An outbox dispatcher enqueues the job ID into Redis/ARQ; workers must be idempotent because delivery may be repeated. This avoids losing jobs between the database commit and Redis enqueue.
- Persist job status, stage, progress, retry count, failure code and timestamps.
- Use polling initially; do not add WebSockets unless a measured requirement justifies them.
- Store binary assets behind an object-storage abstraction: MinIO locally, Cloudflare R2 (S3-compatible) in production.
- Use short-lived presigned upload/download URLs. Never proxy large image uploads through application memory unnecessarily.
- Keep original uploads, normalized inputs, generated source, build artifacts and exports in separate object-key prefixes.

## 4. Repository structure

Use a pnpm + uv monorepo. Keep the structure understandable; do not create folders without an actual responsibility.

```text
frameforge-ai/
├── GEMINI.md
├── README.md
├── ARCHITECTURE.md
├── SECURITY.md
├── .env.example
├── .gitignore
├── .dockerignore
├── compose.yaml
├── pnpm-workspace.yaml
├── apps/
│   └── web/                       # Next.js dashboard and auth UI
├── services/
│   └── backend/
│       ├── pyproject.toml
│       ├── alembic.ini
│       ├── migrations/
│       └── app/
│           ├── api/               # HTTP routes and dependencies
│           ├── core/              # config, logging, errors, security
│           ├── domain/            # domain types and rules
│           ├── application/       # use cases and orchestration interfaces
│           ├── infrastructure/    # DB, Redis, storage, provider adapters
│           ├── vision/            # normalize, OCR, detection, layout
│           ├── generation/        # DesignSpec, Gemini, renderer
│           ├── workflows/         # LangGraph state machine
│           ├── mcp/               # internal MCP tools/resources
│           └── worker/            # ARQ worker entry point and tasks
├── packages/
│   └── api-client/                # generated TypeScript client/types from OpenAPI
├── templates/
│   └── react-page/                # fixed generated-app template and lockfile
├── build-runner/                  # trusted controller; creates isolated build jobs
├── evals/                         # benchmark dataset manifests and evaluation code
├── infra/
│   ├── docker/
│   ├── caddy/
│   └── scripts/
└── docs/
    ├── adr/
    ├── api/
    └── benchmark/
```

Adjust the tree only when a demonstrated implementation need requires it. Avoid premature service splitting.

## 5. Core domain model

At minimum, model these entities with UUID primary keys and UTC timestamps:

- `User`: authenticated account identity.
- `Project`: owner, name, status, target framework, created/updated timestamps.
- `Asset`: project, owner, object key, MIME type, byte size, dimensions, checksum, processing status.
- `Analysis`: asset, vision model/version, OCR output, detected regions, layout observations, status and timing.
- `Generation`: project, source analysis, immutable `DesignSpec` version, generator/model versions, output status.
- `Build`: generation, build image version, status, build logs reference, static artifact key and duration.
- `EvaluationRun`: generation/build, metric values, test results, evaluator versions and dataset version.
- `Job`: type, status, stage, progress, retries, error code and timing.
- `AuditEvent`: actor, action, resource, safe metadata and timestamp.

Every user-owned query must enforce ownership in the backend. Never trust a project/user ID supplied by the browser without authorization checks. Add indexes for ownership, project chronology, status and queue queries. Use JSONB only for flexible, versioned analysis/spec payloads—not as a substitute for all relational structure.

## 6. API contracts

Use versioned REST paths under `/api/v1`. Keep OpenAPI as the backend contract and generate the TypeScript client/types; do not hand-maintain duplicate API DTOs.

Expected routes (names may be refined in an ADR):

- `POST /api/v1/projects`
- `GET /api/v1/projects`
- `GET /api/v1/projects/{project_id}`
- `POST /api/v1/assets/upload-intents`
- `POST /api/v1/assets/{asset_id}/complete`
- `POST /api/v1/projects/{project_id}/analyses`
- `POST /api/v1/projects/{project_id}/generations`
- `GET /api/v1/jobs/{job_id}`
- `GET /api/v1/generations/{generation_id}`
- `POST /api/v1/generations/{generation_id}/refinements`
- `GET /api/v1/generations/{generation_id}/preview`
- `POST /api/v1/generations/{generation_id}/exports`

Long-running operations return a job ID immediately. The frontend displays meaningful stage/progress states and polls with bounded backoff. Use idempotency keys for create/enqueue operations where duplicate submissions would be costly.

## 7. AI workflow

Implement explicit, observable steps:

`validate_asset -> normalize_image -> extract_ocr -> detect_regions -> infer_layout -> build_design_context -> generate_design_spec -> validate_design_spec -> render_project -> request_build -> visual_and_functional_eval -> bounded_repair_or_publish`

Requirements:
- Persist step timing, provider/model identifiers, retries, token/cost metadata where available, and failure reason.
- Keep image analysis, LLM reasoning, code rendering and build execution as separate responsibilities.
- Gemini returns structured JSON matching a strict schema. Reject unknown fields and invalid values.
- Retry only recoverable failures; use bounded retries and a maximum of two visual-repair iterations for the MVP.
- Set request, token, time, image-size and per-user cost limits.
- Add provider interfaces so Gemini/OCR/detector choices can be changed and benchmarked.
- Never send secrets, internal logs, private user data or arbitrary source files to an LLM unless the workflow explicitly needs them.

## 8. Vision and benchmark requirements

Image intake:
- Allow only supported raster image formats; reject SVG and animated formats in the MVP unless safely normalized.
- Verify content by decoding, not by extension or claimed Content-Type.
- Set maximum file bytes, width, height and total pixel count.
- Strip EXIF and normalize orientation/color mode.
- Store a SHA-256 checksum and immutable asset version.

Vision outputs should include normalized coordinates, labels, confidence, OCR text, reading order, inferred regions and evidence provenance. Keep raw observations separate from inferred semantic meaning.

Do not assume pretrained YOLO weights understand UI widgets. Establish a baseline using image-processing/layout heuristics plus OCR, then create an annotated UI dataset and train/evaluate a custom detector if the results justify it.

Benchmark at least:
- OCR character/word error rate where ground truth exists.
- UI detector precision, recall and mAP where labels exist.
- Layout-region detection IoU or an explicitly defined geometry metric.
- DesignSpec schema-valid rate.
- Build success rate.
- Visual similarity (SSIM or a documented perceptual metric), with known limitations.
- Accessibility/test pass rate.
- End-to-end latency, retries, token use and estimated cost per generation.

Compare an interpretable baseline against the enhanced pipeline. Do not report cherry-picked screenshots as an evaluation.

## 9. MCP and agent boundaries

The internal FrameForge MCP server exposes **narrow, typed, project-scoped tools** only. Initial tool candidates:
- `frameforge.get_project_context`
- `frameforge.analyze_asset`
- `frameforge.get_analysis`
- `frameforge.generate_design_spec`
- `frameforge.validate_design_spec`
- `frameforge.request_build`
- `frameforge.get_job_status`
- `frameforge.get_evaluation`
- `frameforge.export_project`

Every tool must validate the caller, project ownership, payload schema, resource limits and permission scope. Use read-only annotations for retrieval tools and mark build/export operations as consequential. Require explicit user approval for external side effects or any destructive action. Record audit events.

Never expose generic `run_shell`, unrestricted filesystem access, arbitrary URL fetching, unrestricted SQL, or the host Docker socket through MCP. Do not let the model invent a project ID or bypass server-side authorization.

Use LangGraph to orchestrate the above capabilities. The agent may recommend or request a build but cannot bypass the build runner's security policy.

## 10. Generated-code execution security

Treat screenshots, OCR text, model output and generated files as untrusted input.

- Only build from the fixed template and allowlisted registry.
- Pin the generated template's dependencies and lockfile; no per-generation dependency installs.
- Run the build in a disposable, non-root container with no network, no host mounts beyond a job-specific workspace, no Docker socket, dropped capabilities, `no-new-privileges`, read-only base filesystem, bounded memory/CPU/PIDs and a hard timeout.
- Mount only the job input and output directories. Never mount application secrets or the host filesystem.
- Validate generated file paths against traversal, symlinks, reserved names and size limits.
- Store build output as static artifacts.
- Prefer a separate registrable domain for previews (for example, a separate preview domain), with strict CSP and no application cookies. If only a subdomain is available, use host-only application cookies (never a parent-domain cookie) and explicitly review same-site behavior. Embed using a sandboxed iframe. Do not serve generated app HTML from the FrameForge app origin.
- Validate outbound links and external assets; default to no arbitrary outbound network access in preview.
- ZIP exports must be generated with safe paths and must not contain `.env`, secrets, caches or internal build files.

## 11. Authentication and authorization

Use Better Auth in the Next.js application with PostgreSQL-backed sessions. Use its JWT plugin/JWKS integration for FastAPI service authorization. The API must validate signature, issuer, audience, expiration and allowed claims/scopes. Use short-lived tokens; do not trust an unsigned user ID header.

- Secure, HttpOnly, SameSite cookies and HTTPS in production.
- CSRF protection for cookie-authenticated mutations.
- Server-side session validation for protected actions; cookie presence alone is not authorization.
- Enforce per-project ownership and role checks in every API/service operation.
- Never store provider API keys in browser storage or return them to the browser.
- Keep Google/Gemini and storage credentials server-side.

If a framework/version change makes this design incompatible, stop and propose an ADR rather than quietly implementing homemade authentication.

## 12. Deployment target

Development:
- Docker Compose for PostgreSQL with pgvector, Redis, MinIO, backend API, ARQ worker, Next.js and build-runner controller.
- Bind data services to the private Compose network; publish only the development web/API entry points on localhost.
- Use local GPU for model experiments where supported; the default application must run without a GPU.

Initial public deployment:
- One EU Hetzner shared-vCPU VM class with approximately 4 vCPU and 8 GB RAM, subject to current price and availability.
- Ubuntu LTS, Docker Compose, Caddy reverse proxy and Cloudflare DNS/proxy.
- Cloudflare R2 for object storage; presigned upload/download URLs.
- Gemini API for generation; no always-on GPU.
- Run web, API, one worker, PostgreSQL and Redis in containers for the first low-traffic release. Keep Postgres/Redis private and persistent.
- Keep build execution in a separate isolated runner boundary; if resource contention appears, move the build runner/worker to a second VM or sandbox provider.
- Keep preview content on a separate origin.
- Encrypted scheduled database backups to R2 and documented restore tests.

Scale only from observed metrics: queue wait time, p95 API latency, CPU/RAM, build duration, OCR/detector duration, database load and Gemini usage. Do not introduce Kubernetes, Kafka, a service mesh or always-on GPU without evidence.

## 13. Observability

Use structured logs with request/job/project correlation IDs. Never log tokens, passwords, raw image bytes or sensitive user content. Record API p50/p95, job queue wait, per-stage duration, worker failures, Gemini usage/cost, build duration, build failure category and evaluation metrics. Add OpenTelemetry traces across API -> queue -> worker -> provider -> build runner where practical.

## 14. Code quality and conventions

- TypeScript strict mode; avoid `any`. Use Zod at runtime boundaries.
- Python typing throughout; Pydantic at external boundaries; Ruff for lint/format; pytest for tests.
- Async all the way only where the dependency supports it; do not block FastAPI's event loop with CPU-bound image work.
- Keep provider SDK calls behind adapters.
- Keep domain logic independent of FastAPI, SQLAlchemy and vendor SDKs where practical.
- Avoid abstractions without at least two real use cases.
- Use small, focused modules; no giant files or generic `utils.py` dumping grounds.
- Add meaningful docstrings for public interfaces, not comments that restate code.
- Pin runtime and dependency versions in lockfiles. Never use `latest` tags in production Dockerfiles.
- Never commit `.env`, keys, tokens, private screenshots or unlicensed datasets.

## 15. Git workflow and commit conventions

Keep Git history clean, atomic, and traceable by phase and monorepo scope.

### Branching
- Keep `main` always green, buildable, and deployable.
- Use short-lived, single-purpose branches off `main` for each phase, feature, or fix:
  - `feat/<scope-or-topic>` (new functionality or phase work)
  - `fix/<scope-or-topic>` (bug fixes)
  - `refactor/<scope-or-topic>` (structural improvements without behavior change)
  - `docs/<topic>` / `chore/<topic>` / `eval/<experiment>`
- Keep branches scoped to one requested phase or logical unit. Merge cleanly (prefer squash-merge or fast-forward rebase for linear history) and delete merged branches.

### Commit messages (Conventional Commits)
Use `<type>(<scope>): <imperative summary>` with a subject line of 72 characters or fewer and no trailing period.

- **Types**: `feat`, `fix`, `refactor`, `test`, `docs`, `chore`, `build`, `ci`, `perf`, `security`.
- **Scopes** (aligned with Section 4): `root`, `web`, `backend`, `worker`, `api-client`, `templates`, `build-runner`, `vision`, `generation`, `workflows`, `mcp`, `evals`, `infra`, `docs`, `adr`, `deps`.
- **Body & footers**: Explain *why* when non-obvious, reference ADRs or benchmark IDs where relevant, and add `BREAKING CHANGE:` if an API, schema, or `DesignSpec` version breaks compatibility.

### Commit hygiene and safety
- Make small, atomic commits: separate dependency/lockfile updates, schema migrations, core implementation, and unrelated cleanups rather than bundling an entire phase into one giant commit.
- Always commit `pnpm-lock.yaml` and `uv.lock` together with the `package.json` / `pyproject.toml` changes that generated them.
- Stage files explicitly by path and inspect `git status` and `git diff --staged` before committing; avoid blind `git add -A`.
- Never commit `.env`, keys, tokens, credentials, local storage/DB data, private screenshots, large model weights, or unlicensed datasets.
- Run formatting, lint, type checks, and relevant tests before committing; never commit broken migrations or failing checks to `main`.
- Never force-push (`git push --force`), bypass hooks (`--no-verify`), or run destructive history rewrites (`git reset --hard`, `git clean -fd`) without explicit user confirmation.

## 16. Testing and definition of done

For each feature:
1. Write/adjust tests before or alongside implementation.
2. Run formatting, lint, type checks and relevant unit/integration tests.
3. Run the web build and backend import/startup checks when affected.
4. Use Playwright for user-visible flows.
5. Verify authorization and malformed/untrusted input cases for sensitive endpoints.
6. Report exact commands run and results. Do not claim tests passed unless they were run in the current task.

A phase is not complete without: working code, tests, updated docs, clean atomic commits (with no secrets or untracked leftovers), and a concise handoff describing changed files, commands/results, known limitations and the next smallest step.

## 17. Antigravity operating rules

- Read this file first, inspect the existing repository, then plan the requested task.
- Implement one phase at a time. Do not scaffold the entire product in one giant change.
- Do not silently replace the selected stack or add services/libraries without justification.
- Do not overwrite existing user work. Inspect before editing.
- Prefer official documentation and Context7 for current APIs; verify version-specific features.
- Ask before destructive migrations, deleting data, changing deployment infrastructure or introducing paid services.
- Stop after the requested phase and provide a verification report. Wait for the next explicit prompt before starting the next phase.
