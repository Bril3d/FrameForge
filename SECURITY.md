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
   - Future isolated project build containers will run without network access, without the host Docker socket, with dropped Linux capabilities, and with strict resource/time limits.
