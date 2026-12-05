# FrameForge Build Runner Controller

Trusted host-side build controller boundary responsible for launching disposable,
non-root, networkless container builds using `infra/docker/build-sandbox.Dockerfile`.

## Trust Boundary Invariants

- **Never** mount `/var/run/docker.sock` inside build job containers or application/worker containers.
- Build containers execute `infra/docker/build-sandbox.Dockerfile` (`node:24.13.1-slim` with `npm ci --ignore-scripts` run at image build time ONLY).
- Per-job runtime flags:
  - `--rm --init`
  - `--user 65534:65534`
  - `--network none`
  - `--cap-drop ALL`
  - `--security-opt no-new-privileges:true`
  - `--read-only`
  - `--tmpfs /tmp:rw,noexec,nosuid,nodev,size=128m`
  - `--cpus 1.0 --memory 512m --memory-swap 512m --pids-limit 64`
  - Read-only `/workspace/src_in` (accepting ONLY `index.html`, `src/App.tsx`, `src/design-spec.json`)
  - Ephemeral empty `/workspace/dist_out`

## Building the Sandbox Image

From the repository root:

```powershell
docker build -f infra/docker/build-sandbox.Dockerfile -t frameforge-build-sandbox:1.0 .
```
