# FrameForge AI — EU Single-VPS Production Deployment Runbook

> Scope: Deployment blueprint for a low-traffic public MVP on one EU shared-vCPU VM (~4 vCPU / 8 GB RAM, e.g., Hetzner CX32 / CPX31 class) with Caddy HTTPS, Docker Compose, Cloudflare DNS/R2, and Gemini API. **Do not deploy public workloads or provision paid cloud infrastructure without explicit approval.**

---

## 1. Architecture & Ingress Topology

```text
Internet
  │ HTTPS (443/tcp) & ACME HTTP (80/tcp)
  ▼
Cloudflare DNS / Proxy
  ├── app.frameforge.example       ──► Caddy (only public ingress) ──► web:3000 & backend:8000
  └── frameforge-preview.example   ──► Caddy (cookie-stripped)     ──► preview:4100 (R2 artifacts)

Private Docker Networks (zero host port bindings):
  - frameforge_edge   : caddy, web, backend, preview
  - frameforge_data   : postgres (pgvector), redis, web, backend, worker  [internal: true — NO egress]
  - frameforge_egress : backend, worker, preview                          [HTTPS egress to R2 & Gemini]
```

Key boundaries:
- **Separate preview origin**: Configure `PREVIEW_DOMAIN` on a separate registrable domain from `APP_DOMAIN` so sandboxed iframe previews never share cookies or origin privileges with the main dashboard.
- **No public data ports**: `postgres`, `redis`, `worker`, and internal MCP (`stdio` / localhost) bind no host ports.

---

## 2. Host Provisioning & OS Hardening (Ubuntu 24.04 LTS)

1. **Create non-root deploy user**:
   ```bash
   adduser deploy
   usermod -aG sudo,docker deploy
   mkdir -p /home/deploy/.ssh && chmod 700 /home/deploy/.ssh
   # Install Ed25519 public key into /home/deploy/.ssh/authorized_keys (chmod 600)
   ```

2. **Harden SSH (`/etc/ssh/sshd_config.d/99-hardening.conf`)**:
   ```ini
   PermitRootLogin no
   PasswordAuthentication no
   KbdInteractiveAuthentication no
   PubkeyAuthentication yes
   AuthenticationMethods publickey
   X11Forwarding no
   AllowAgentForwarding no
   AllowTcpForwarding no
   AllowUsers deploy
   ```
   Validate with `sudo sshd -t && sudo systemctl reload ssh`.

3. **Configure Firewall (`ufw`)**:
   ```bash
   sudo ufw default deny incoming
   sudo ufw default allow outgoing
   sudo ufw limit 22/tcp     # Rate-limited SSH (or restrict strictly to admin VPN/IP)
   sudo ufw allow 80/tcp     # ACME HTTP-01 + automatic HTTP->HTTPS redirect
   sudo ufw allow 443/tcp    # HTTPS ingress via Caddy
   sudo ufw enable
   ```

4. **Enable Automatic Security Updates & Intrusion Prevention**:
   ```bash
   sudo apt-get update && sudo apt-get install -y unattended-upgrades fail2ban awscli jq
   sudo dpkg-reconfigure -f noninteractive unattended-upgrades
   sudo systemctl enable --now fail2ban
   ```

---

## 3. Cloudflare DNS & R2 Configuration

1. **DNS**:
   - `A` / `AAAA` for `app.frameforge.example` -> VPS public IP (Cloudflare proxy enabled, Full Strict SSL/TLS mode).
   - `A` / `AAAA` for `frameforge-preview.example` -> VPS public IP.
   - Custom domain on R2 bucket (`uploads.frameforge.example`) for browser presigned PUT uploads, enforcing strict CORS for `https://app.frameforge.example` only.
2. **R2 Credentials**:
   - Create an R2 API token scoped **only** to `frameforge-prod-assets` (`Object Read & Write`).
   - Store the private keypair only in `/opt/frameforge/.env.prod` (`chmod 600`) and never commit it to Git.

---

## 4. Secrets Injection & Deployment Steps

1. Clone repository into `/opt/frameforge` and copy template:
   ```bash
   cp .env.prod.example .env.prod
   chmod 600 .env.prod
   ```
2. Generate strong secrets (`openssl rand -hex 32`) for `POSTGRES_PASSWORD`, `BETTER_AUTH_SECRET`, and `PREVIEW_SIGNING_SECRET`.
3. Create backup passphrase file (`chmod 400 /etc/frameforge/backup.passphrase`).
4. Start data services, run database migrations, and launch the full stack cleanly:
   ```bash
   docker compose -f compose.prod.yaml --env-file .env.prod up -d postgres redis
   docker compose -f compose.prod.yaml --env-file .env.prod run --rm backend alembic upgrade head
   docker compose -f compose.prod.yaml --env-file .env.prod up -d
   ```
5. Build the unprivileged build-sandbox image cleanly if host build execution is enabled on a dedicated runner host:
   ```bash
   docker build -f infra/docker/build-sandbox.Dockerfile -t frameforge-build-sandbox:1.0 .
   ```
   > **Important Isolation Note**: For production public release, keep `worker` isolated without mounting `/var/run/docker.sock` inside the API or worker containers. Delegate `BUILD_RUNNER_MODE=docker_isolated` execution either to a dedicated restricted host controller or an isolated second VM/sandbox boundary when build volume grows.

---

## 5. Backups, Restore Drills & Basic Monitoring

- **Encrypted Daily PostgreSQL Backups** (`crontab` on host at 02:15 UTC):
  ```cron
  15 2 * * * cd /opt/frameforge && set -a && . ./.env.prod && set +a && ./infra/scripts/backup_postgres_to_r2.sh >> /var/log/frameforge-backup.log 2>&1
  ```
- **Monthly Restore Drill** (verifies SHA-256 + AES-256 decryption + `pg_restore` into scratch DB):
  ```bash
  cd /opt/frameforge && set -a && . ./.env.prod && set +a
  ./infra/scripts/restore_postgres_from_r2.sh frameforge-20261210T021500Z.dump.enc
  ```
- **Monitoring**: Run `./infra/scripts/health_monitor.sh` via systemd timer / cron every 5 minutes (checks `/api/v1/ready`, preview `/healthz`, Redis queue depth `LLEN arq:queue`, and root disk usage threshold `<80%`).

---

## 6. Estimated Operational Costs & Scaling Assumptions

| Component | Baseline Choice (MVP) | Approximate Monthly Cost (USD/EUR) | Notes / Scaling Trigger |
| --- | --- | --- | --- |
| EU Compute VM | 1x Hetzner ~4 vCPU / 8 GB RAM + ~80 GB NVMe | ~€7–€15 / mo | Scale or split `worker`/`build-runner` to a second VM if ARQ queue wait p95 > 30s or RAM exceeds 80% during concurrent OCR runs. |
| Object Storage | Cloudflare R2 (`frameforge-prod-assets` + backups) | ~\$0–\$2 / mo (10 GB free tier, zero egress fee) | Enforce R2 lifecycle expiration on `uploads/*/original` after 7–30 days once normalized. |
| Gemini API | Pay-as-you-go server-side inference | Variable by usage | Protected via `RATE_LIMIT_MUTATION_PER_MINUTE` (30/min) and bounded max retries/repair loop (`<=2`). |
| TLS & DNS | Caddy ACME + Cloudflare Free DNS | \$0 | Upgrade only if custom enterprise WAF rules are required. |

