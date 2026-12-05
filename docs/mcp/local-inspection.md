# FrameForge Internal MCP Server — Local Inspection Guide

The internal FrameForge MCP server (`services/backend/app/mcp/server.py`) uses the official Model Context Protocol Python SDK (`mcp==2.3.0`) and exposes **only** nine narrow, project-scoped tools:

| Tool | Read-Only | Consequential (`approved=true` required) | Required Scope |
|---|---|---|---|
| `frameforge.get_project_context` | Yes | No | `projects:read` |
| `frameforge.analyze_asset` | No | No | `projects:write` |
| `frameforge.get_analysis` | Yes | No | `projects:read` |
| `frameforge.generate_design_spec` | No | No | `projects:write` |
| `frameforge.validate_design_spec` | Yes | No | `projects:read` |
| `frameforge.request_build` | No | **Yes** (`destructiveHint=true`) | `projects:write` |
| `frameforge.get_job_status` | Yes | No | `projects:read` |
| `frameforge.get_evaluation` | Yes | No | `projects:read` |
| `frameforge.export_project` | No | **Yes** (`destructiveHint=true`) | `projects:write` |

Generic shell, filesystem, SQL, arbitrary URL fetching, and Docker tools are strictly excluded.

## Running Locally with MCP Inspector (`stdio`)

1. Start local Postgres, Redis, MinIO, and Better Auth (`web`):

```powershell
docker compose up -d postgres redis minio web
```

2. Obtain a short-lived signed JWT from Better Auth (`/api/auth/token` when signed in at `http://localhost:3000`) and set environment variables pointing to local Compose ports:

```powershell
$env:DATABASE_URL="postgresql+asyncpg://frameforge:frameforge_dev_password@127.0.0.1:5433/frameforge"
$env:REDIS_URL="redis://127.0.0.1:6379/0"
$env:S3_ENDPOINT_URL="http://127.0.0.1:9000"
$env:AUTH_JWKS_URL="http://127.0.0.1:3000/api/auth/jwks"
$env:AUTH_ISSUER="http://127.0.0.1:3000"
$env:AUTH_AUDIENCE="frameforge-api"
$env:FRAMEFORGE_MCP_TOKEN="<your-short-lived-jwt>"
```

3. Launch the official MCP Inspector against the stdio entrypoint:

```powershell
npx @modelcontextprotocol/inspector uv run --project services/backend --no-sync python -m app.mcp.server
```

4. In the Inspector UI:
   - Inspect `tools/list` annotations (`readOnlyHint`, `destructiveHint`, `openWorldHint`).
   - Test read-only calls (`frameforge.get_project_context`) and confirm invalid/expired tokens, missing `projects:write` scope, cross-tenant project IDs, and `approved=false` consequential calls are rejected and recorded in `audit_events`.

## Headless Streamable HTTP Mode (Localhost Only)

```powershell
uv run --project services/backend --no-sync python -m app.mcp.server --transport streamable-http
```

## Security Guarantees

- Every tool validates the caller JWT signature, issuer, audience, expiration, and scopes via `JWKSVerifier`.
- Project/resource ownership is enforced through backend application services on every request.
- Every tool call—allowed, denied, or blocked pending approval—is recorded in `audit_events` (`mcp.tool_executed`, `mcp.tool_denied`, `mcp.approval_required`).
