# FrameForge AI — Phase 7 Threat Model & Residual Risks

> Scope: Trusted build-runner controller, disposable container build execution, isolated preview artifact publishing, and safe ZIP archive export.

## 1. Security Assumptions & Trust Boundaries

FrameForge AI treats **all** user uploads, OCR text, model-generated `DesignSpec` payloads, rendered TSX files, and build outputs as untrusted data. Execution relies on four strict trust boundaries:

1. **Boundary A — Input Staging (`Generation` -> Build Input Workspace)**:
   - Untrusted files come only from `generated/{project_id}/{generation_id}/...` after `DesignSpec` Pydantic validation and static `DeterministicReactRenderer` checks.
   - `package.json`, `package-lock.json`, `tsconfig.json`, `vite.config.ts`, `node_modules/`, dotfiles, and executable scripts are **never** accepted from per-build inputs; only `index.html`, `src/App.tsx`, and `src/design-spec.json` are overlaid onto the fixed pinned template inside the sandbox image.

2. **Boundary B — Trusted Controller (`build-runner/`) vs Disposable Build Container (`frameforge-build-sandbox`)**:
   - The web/API server and ARQ worker containers must **never** receive `/var/run/docker.sock`.
   - Only the dedicated `build-runner` controller talks to the container runtime to start disposable build containers.
   - The build job container itself receives **no Docker socket**, **no network (`--network none`)**, **no application secrets/env vars**, **no root privileges (`--user 65534:65534`)**, **no capabilities (`--cap-drop ALL`, `no-new-privileges`)**, a **read-only root filesystem (`--read-only`)**, a bounded `noexec` `/tmp` tmpfs, hard CPU/RAM/PID limits (`--pids-limit 64`), read-only job input mount, and a hard kill timeout.

3. **Boundary C — Object Store Prefixes & Isolated Preview Host (`services/backend/app/preview/host.py`)**:
   - Build static artifacts live strictly under `artifacts/{project_id}/{generation_id}/{build_id}/dist/...`, separate from `uploads/`, `normalized/`, `generated/`, `exports/`, and build logs (`artifacts/.../build.log`).
   - The preview host runs with **no application database credentials**, **no Better Auth secrets**, and **no Gemini API keys**. It verifies short-lived HMAC-SHA256 capability URLs bound to `(project_id, generation_id, build_id, exp)` and only reads keys under `artifacts/.../dist/...`.
   - The preview origin (`PREVIEW_ORIGIN`) is required to differ from the main application origin (`APP_ORIGIN`), preferring a distinct registrable domain in production (or distinct host in local development, e.g., `http://127.0.0.1:4100` vs `http://localhost:3000`). Better Auth cookies are strictly **host-only** (`crossSubDomainCookies.enabled = false`, `HttpOnly`, `SameSite=Lax`, `Secure` in production).
   - Preview responses send strict security headers including `Content-Security-Policy` (`default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'none'; form-action 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; frame-ancestors <APP_ORIGINS>`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`.
   - The dashboard embeds the preview URL inside `<iframe sandbox="allow-scripts">` (omitting `allow-same-origin` so the frame gets an opaque `null` origin).

4. **Boundary D — Safe ZIP Export**:
   - Export archives are generated strictly from validated source manifests into `exports/{project_id}/{generation_id}/{export_id}.zip` and delivered via short-lived presigned S3/R2 download URLs (or authenticated bounded response).
   - Traversal segments (`..`), symlinks, `.env*`, key material (`*.pem`, `*.key`), `node_modules/`, `.git/`, `dist/`, caches, and internal logs are explicitly blocked, and uncompressed size/file count caps mitigate zip bombs.

---

## 2. Threat Matrix & Mitigations

| Threat | Attack Vector | Mitigation Enforced | Verification Test |
|---|---|---|---|
| **Dependency / Script RCE** | Crafted `package.json` `postinstall` or modified `vite.config.ts` | Build container ignores/rejects `package.json` & configs in untrusted input; `node_modules` pre-installed via `npm ci --ignore-scripts` at sandbox image build time; never runs `npm install` at runtime | `test_build_runner_rejects_package_json_and_disallowed_inputs` |
| **Path Traversal & Symlink Escape** | `../`, `\`, NUL bytes, or symlinks inside input/output/ZIP staging | Strict POSIX segment validation, symlink rejection (`is_symlink()`), and canonical subpath `is_relative_to()` verification on inputs, outputs, preview paths, and ZIP entries | `test_rejects_path_traversal_and_symlinks_*`, `test_zip_export_rejects_traversal_and_symlinks` |
| **Docker Socket Escape** | Compromised build script mounting or accessing `/var/run/docker.sock` | Host Docker socket is **never** mounted into build job container (verified in container command spec) or worker container | `test_docker_command_enforces_hardened_isolation_flags` |
| **Network SSRF / Data Exfiltration** | Build code or preview JS making outbound HTTP requests to internal services or metadata endpoints | Build container launched with `--network none`; preview host enforces CSP `connect-src 'none'`, `img-src 'self'`, `form-action 'none'`, `frame-src 'none'` | `test_docker_command_enforces_network_none`, `test_preview_host_enforces_strict_csp_and_headers` |
| **Resource Exhaustion / Fork Bomb** | Infinite Vite build loop, `while(true) fork()`, huge output bundle / zip bomb | Hard timeout + `docker rm -f`, `--cpus`, `--memory`, `--memory-swap`, `--pids-limit 64`, bounded input/output file size & count caps | `test_build_timeout_kills_execution`, `test_rejects_oversized_files_and_zip_bomb` |
| **Cross-Project / Private Artifact Leak** | Guessing `build_id`/`generation_id` or requesting `uploads/` / `build.log` from preview origin | Backend checks `Project.owner_id == user.id` before minting signed preview tokens; preview host checks constant-time HMAC signature + expiry and serves `artifacts/.../dist/` only | `test_preview_host_blocks_tampered_expired_and_non_dist_paths`, `test_cross_user_build_and_export_blocked` |
| **Session Cookie Theft via Preview XSS** | Malicious JS inside preview reading FrameForge session cookie | Separate preview origin, host-only cookies (`crossSubDomainCookies.enabled = false`), `HttpOnly`, and `<iframe sandbox="allow-scripts">` (opaque `null` origin without `allow-same-origin`) | `test_preview_config_blocks_same_origin_as_app`, Better Auth host-only config |
| **Fail-Open Unisolated Fallback** | Deploying local dev stub into production without Docker isolation | `BUILD_RUNNER_MODE=local_dev_stub` is explicitly rejected (`PRODUCTION_SANDBOX_BLOCKED`) whenever `ENVIRONMENT=production`; non-prod builds clearly report `isolation_verified=False` | `test_production_blocks_local_dev_stub` |

---

## 3. Environment Isolation Reality & Residual Risks

### Current Environment Assessment
- **Host Docker Engine (`linux/amd64` 29.2.0 via Docker Desktop)**: Supports `--network none`, `--cap-drop ALL`, `--security-opt no-new-privileges:true`, `--read-only`, `--tmpfs ...:noexec,nosuid,nodev`, `--cpus`, `--memory`, `--pids-limit`, and non-root `--user 65534:65534`.
- **Worker Container in Compose (`frameforge-ai-worker`)**: Intentionally has **no** Docker socket mount. When `build-runner` HTTP controller is not attached on a restricted dev/CI host, builds use the explicitly unisolated **`local_dev_stub`** (`BUILD_RUNNER_MODE=local_dev_stub`), which enforces path/symlink/size/timeout validation but **does not provide container/kernel isolation** and is **hard-blocked in `production`**.

### Residual Risks
1. **Shared Host Kernel**: Standard Docker (`runc`) containers share the host Linux kernel; a zero-day kernel exploit inside a build container would target the container host. Mitigation path for high-risk scale: run `build-runner` on a dedicated isolated build VM or microVM runtime (`gVisor` `runsc` / Kata / Firecracker).
2. **Same-Host Subdomain Fallback**: If an operator deploys the preview host on a subdomain of the main app instead of a separate registrable domain, host-only cookies prevent subdomain transmission, **except** older browser quirks around cookie tossing or TLS wildcard certs. Production deployment must use a separate registrable domain for previews.
3. **Node/Vite Template Supply Chain**: The pre-baked `frameforge-build-sandbox` image relies on npm packages pinned in `templates/react-page/package-lock.json`; periodic dependency CVE updates require rebuilding the sandbox image digest cleanly.
