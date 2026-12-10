# FrameForge AI — Phase 10 Focused Security Review

**Review Date**: 2026-12-10  
**Scope**: Full-stack MVP security audit across backend (`services/backend`), web (`apps/web`), build sandbox (`build-runner`), preview host (`app.preview.host`), MCP server (`app.mcp.server`), and deployment/CI infrastructure (`compose.prod.yaml`, `infra/`).

---

## 1. Vulnerability-Class & Boundary Audit

| Surface | Verified Controls | Phase 10 Fixes / Residual Risks |
| --- | --- | --- |
| **Authentication** | Better Auth (PostgreSQL sessions) + short-lived (`15m`) asymmetric JWT (`EdDSA`/`RS256`/`ES256`) verified via remote JWKS in `JWKSVerifier`. Disallows `none`, `HS*`, missing `sub`/`exp`/`iss`/`aud`. Unsigned header trust is rejected. | **Fixed in Phase 10**: `apps/web/src/lib/auth.ts` now loads `trustedOrigins` dynamically from `APP_ORIGINS` / `BETTER_AUTH_URL` rather than localhost-only defaults; production `Settings` rejects weak/dev secrets and plain HTTP external endpoints. |
| **Ownership Checks (IDOR)** | `get_owned_project`, `get_owned_asset`, `get_owned_analysis`, `get_owned_generation`, `get_owned_build`, `get_owned_job`, and `list_owned_evaluation_runs` all filter by authenticated `owner.id` at the query layer. Malformed UUIDs return `422`; cross-user access returns `404` or empty list. | Audited `GET /api/v1/evaluations` and `test_eval_runner_and_mlflow.py`; verified cross-tenant isolation returns `total == 0` for non-owners. |
| **Upload Handling** | Presigned S3/R2 PUT (`S3ObjectStorage`) keeps large bodies out of FastAPI memory. Completion streams bounded `max_bytes`, validates object keys (`validate_object_key`), decodes raster image with Pillow, rejects SVG & animated images, strips EXIF metadata, normalizes RGB orientation, and stores immutable SHA-256 object keys. | No server-side ImageMagick/arbitrary decoders; ensure R2 bucket CORS + custom domain restrict PUT size cleanly via bucket policy where supported. |
| **MCP Tools** | `app.mcp.server` exposes strictly the 9 allowlisted, Pydantic `extra="forbid"` project-scoped tools with explicit read-only vs consequential annotations, ownership checks per call, approval enforcement before `request_build`/`export_project`, and `AuditEvent` logging. Zero `run_shell`, unrestricted SQL, filesystem, or Docker tools exist. | **Harden later**: When deploying MCP over any local transport, keep bound strictly to stdio / localhost authenticated by short-lived JWT per call (`auth_token`). |
| **Generated-Code Execution** | Model outputs strictly validated Pydantic `DesignSpec` (`extra="forbid"`, depth `<= 8`, node cap `<= 120`, dangerous JS/HTML regex filter, strict scheme allowlists). `DeterministicReactRenderer` allows only templated registry imports; `build-runner` runs non-root (`65534:65534`), `--network none`, `--cap-drop ALL`, `no-new-privileges`, `--read-only`, `noexec` `/tmp`, CPU/RAM/PID caps, and hard timeout. Production blocks `local_dev_stub`. | **Operational Boundary (Residual Risk)**: In `compose.prod.yaml`, neither `backend` nor `worker` mounts `/var/run/docker.sock`. Live `docker_isolated` builds require running the worker/build-runner directly on a dedicated hardened host service or isolated runner VM (documented in [EU VPS Runbook](../deployment/eu-vps-runbook.md)). |
| **Preview Isolation** | Preview host (`app.preview.host`) runs separate from API/auth DB without `GEMINI_API_KEY` or `BETTER_AUTH_SECRET`, validates HMAC URL signatures (`verify_preview_signature`), restricts paths under `artifacts/{project_id}/{generation_id}/{build_id}/dist/`, sets `default-src 'none'`, `connect-src 'none'`, `frame-ancestors`, and strips `Set-Cookie` at Caddy. Embedded via `<iframe sandbox="allow-scripts">` (no `allow-same-origin`). | Recommend assigning a separate registrable domain (`PREVIEW_DOMAIN` vs `APP_DOMAIN`) in DNS to maximize browser origin isolation. |
| **Secrets & Logging** | `Settings` excludes secrets from git/Docker contexts; `JsonLogFormatter` & `redact_text` mask Bearer tokens, URL credentials, SigV4 query signatures, and sensitive dict keys. | **Fixed in Phase 10**: Added Gemini API key (`AIza...`) redaction and `signing_secret`/`better_auth` key masking in `app/core/logging.py`; added fail-fast validation in `app/core/config.py`; added Gitleaks CI scanning. |
| **SSRF** | Zero server-side fetching of user-supplied image or link URLs (`ImageNode` accepts only `placeholder:<slug>`, `/assets/<path>`, or `asset:<uuid>`). External Gemini SDK calls target Google endpoints only. | Validate `AUTH_JWKS_URL` and `S3_ENDPOINT_URL` strictly via admin server env vars only (never user input). |
| **CSRF** | Better Auth cookies use `httpOnly: true`, `sameSite: "lax"`, `secure: true` in production, and `crossSubDomainCookies.enabled = false`. | **Fixed in Phase 10**: Added `apps/web/src/proxy.ts` enforcing `Origin`/`Referer` + `Sec-Fetch-Site` CSRF validation on unsafe methods (`POST`, `PUT`, `PATCH`, `DELETE`) under `/api/*`. |
| **CORS** | FastAPI `CORSMiddleware` restricts methods and headers explicitly to configured `cors_origins`; MinIO/R2 bucket CORS scopes allowed origins. | **Fixed in Phase 10**: `Settings` rejects wildcard `"*"` CORS/APP origins at startup across all environments. |
| **Rate Limits** | Caddy enforces upstream request body ceilings (`15MB` app, `1MB` preview). | **Fixed in Phase 10**: Implemented `SlidingWindowRateLimiter` (Redis ZSET + bounded in-memory fallback) returning structured HTTP `429` + `Retry-After` on API traffic (`120 req/min` reads, `30 req/min` mutations by default). |
| **Exports** | `build_safe_zip_bytes` strictly allowlists approved source/static extensions, blocks traversal/symlinks/`.env`/`.git`/`node_modules`/logs/caches, bounds per-file and total uncompressed archive sizes, and enforces ownership before returning short-lived presigned export URLs. | Verified by adversarial unit tests in `test_safe_zip_export.py` and API tests in `test_builds_and_exports_api.py`. |

---

## 2. Prioritized Findings Summary

- **Resolved Must-Fix Items (Landed in Phase 10)**:
  1. Production startup guard forbidding placeholder dev credentials, `local_dev_stub`, HTTP presign/preview URLs, and wildcard CORS origins (`app/core/config.py`).
  2. Application-layer sliding-window rate limiter returning HTTP `429` (`app/core/rate_limit.py`, `app/main.py`).
  3. Next.js BFF Origin/Referer CSRF enforcement (`apps/web/src/proxy.ts`), response security headers (`apps/web/next.config.ts`), and env-driven `trustedOrigins` (`apps/web/src/lib/auth.ts`).
  4. API key (`AIza...`) log redaction (`app/core/logging.py`) and disabling FastAPI Swagger/OpenAPI endpoints when `ENVIRONMENT=production`.
  5. Hardened multi-stage Dockerfiles, `.dockerignore`, private network segmentation in `compose.prod.yaml`, Caddy TLS/headers, and CI secret/dependency/container vulnerability scanning.

- **Residual Risk / Harden Later**:
  - **Containerized Build Runner Boundary**: Do not mount host `/var/run/docker.sock` inside public-facing containers. If builds run on the same VM, execute `build-runner` as a restricted host daemon (or isolated second VM / rootless sandbox service) rather than granting `worker` host Docker socket access.
  - **Distributed Bruteforce / Account Lockout**: Better Auth email sign-in inherits Caddy/proxy IP throttling; adding Better Auth rate-limit plugin storage in Redis should be prioritized before high-volume public onboarding.

