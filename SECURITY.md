# FrameForge AI — Security Baseline

This repository enforces the security boundaries specified in [GEMINI.md](GEMINI.md):

1. **Untrusted inputs**: Screenshots, OCR text, model outputs, and generated files are treated as untrusted input.
2. **No arbitrary code execution**: The generation pipeline produces schema-validated JSON (`DesignSpec`) rendered deterministically into an allowlisted component catalog—never arbitrary model-generated code or shell commands.
3. **Secrets & environment hygiene**:
   - `.env` and key material (`*.pem`, `*.key`, `*.p12`) are gitignored and excluded from Docker build contexts via `.dockerignore`.
   - `.env.example` contains local-only placeholder values.
   - Structured logs never emit tokens, passwords, or raw image bytes.
4. **Network & container isolation**:
   - Data services (`postgres`, `redis`, `minio`) run on the private `frameforge_internal` Docker network without public port bindings.
   - Application Docker images run as non-root users (`appuser` UID `1001` for backend/worker; `node` UID `1000` for web) and avoid `:latest` base tags.
   - Disposable project build containers (`infra/docker/build-sandbox.Dockerfile` via `build-runner/`) run as non-root UID/GID `65534:65534` with `--network none`, no host Docker socket, `--cap-drop ALL`, `--security-opt no-new-privileges:true`, `--read-only` root filesystem, `noexec` `/tmp` tmpfs, bounded CPU/memory/PIDs, read-only validated inputs, and hard timeouts.
   - `local_dev_stub` fallback is strictly blocked when `ENVIRONMENT=production`.
5. **Isolated Preview & Safe ZIP Export**:
   - Built static artifacts are published under `artifacts/{project_id}/{generation_id}/{build_id}/dist/` and served from a dedicated preview host (`PREVIEW_ORIGIN`) separated from the FrameForge application origin, enforcing strict CSP (`default-src 'none'; connect-src 'none'; ...`) and embedded inside `<iframe sandbox="allow-scripts">` without `allow-same-origin`.
   - Better Auth cookies are strictly host-only (`crossSubDomainCookies.enabled = false`, `HttpOnly`, `SameSite=Lax`, `Secure` in production).
   - Detailed threat model and residual risks: [docs/security/phase7-threat-model.md](docs/security/phase7-threat-model.md).
