from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from uuid import UUID

from app.builds.validators import (
    SandboxSecurityError,
    ValidatedOutputArtifact,
    validate_build_input_files,
    validate_build_output_dir,
)
from app.core.config import Settings


class SandboxBlockedError(SandboxSecurityError):
    """Raised when build execution cannot meet required isolation guarantees."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "PRODUCTION_SANDBOX_BLOCKED",
    ) -> None:
        super().__init__(message, error_code=error_code)


class SandboxTimeoutError(SandboxSecurityError):
    """Raised when a build container exceeds its hard execution timeout."""

    def __init__(self, message: str = "Build container exceeded hard timeout.") -> None:
        super().__init__(message, error_code="BUILD_TIMEOUT")


@dataclass(frozen=True)
class BuildPolicy:
    """Strict resource and container isolation policy for disposable builds."""

    image: str = "frameforge-build-sandbox:1.0"
    timeout_seconds: int = 60
    cpus: str = "1.0"
    memory_limit: str = "512m"
    pids_limit: int = 64


@dataclass(frozen=True)
class BuildRunnerOutcome:
    """Result returned by a build runner execution."""

    artifacts: list[ValidatedOutputArtifact]
    log_text: str
    sandbox_mode: str
    isolation_verified: bool
    build_image_version: str
    duration_ms: int
    metadata: dict[str, object] = field(default_factory=dict)


class BuildSandboxPort(Protocol):
    """Port implemented by isolated Docker build runner and explicit dev stub."""

    async def execute(
        self,
        *,
        build_id: UUID,
        input_files: dict[str, bytes],
        workspace_root: Path | None = None,
    ) -> BuildRunnerOutcome:
        """Execute a deterministic build over validated inputs and return validated artifacts."""
        ...


def _default_subprocess_executor(cmd: list[str], timeout_seconds: int) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")},
    )
    combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
    return proc.returncode, combined


def _stage_validated_inputs(input_dir: Path, validated: dict[str, bytes]) -> None:
    resolved_root = input_dir.resolve()
    for rel_path, content in validated.items():
        target = (resolved_root / rel_path).resolve()
        if not target.is_relative_to(resolved_root):
            raise SandboxSecurityError(f"Staged path escaped input directory: {rel_path}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


class DockerSandboxBuildRunner:
    """Trusted controller launching disposable hardened non-root build containers."""

    def __init__(
        self,
        *,
        policy: BuildPolicy,
        command_executor: Callable[[list[str], int], tuple[int, str]] | None = None,
    ) -> None:
        self._policy = policy
        self._executor = command_executor or _default_subprocess_executor

    def build_docker_run_command(
        self,
        *,
        container_name: str,
        input_dir: Path,
        output_dir: Path,
    ) -> list[str]:
        """Construct hardened `docker run` arguments without Docker socket, network, or secrets."""
        return [
            "docker",
            "run",
            "--rm",
            "--init",
            "--name",
            container_name,
            "--user",
            "65534:65534",
            "--network",
            "none",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=128m",
            "--cpus",
            self._policy.cpus,
            "--memory",
            self._policy.memory_limit,
            "--memory-swap",
            self._policy.memory_limit,
            "--pids-limit",
            str(self._policy.pids_limit),
            "--mount",
            f"type=bind,src={input_dir},dst=/workspace/src_in,readonly",
            "--mount",
            f"type=bind,src={output_dir},dst=/workspace/dist_out",
            "--env",
            "NODE_ENV=production",
            self._policy.image,
        ]

    async def execute(
        self,
        *,
        build_id: UUID,
        input_files: dict[str, bytes],
        workspace_root: Path | None = None,
    ) -> BuildRunnerOutcome:
        """Stage inputs safely, launch disposable build container, and validate outputs."""
        validated_inputs = validate_build_input_files(input_files)
        base_tmp = Path(
            await asyncio.to_thread(
                tempfile.mkdtemp,
                prefix="ff_sandbox_",
                dir=str(workspace_root) if workspace_root else None,
            )
        )
        started = time.perf_counter()
        container_name = f"ff-build-{build_id.hex[:16]}"
        try:
            in_dir = base_tmp / "src_in"
            out_dir = base_tmp / "dist_out"
            in_dir.mkdir(parents=True, exist_ok=True)
            out_dir.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(_stage_validated_inputs, in_dir, validated_inputs)

            cmd = self.build_docker_run_command(
                container_name=container_name,
                input_dir=in_dir.resolve(),
                output_dir=out_dir.resolve(),
            )
            try:
                returncode, log_text = await asyncio.to_thread(
                    self._executor,
                    cmd,
                    self._policy.timeout_seconds,
                )
            except (TimeoutError, subprocess.TimeoutExpired) as exc:
                await asyncio.to_thread(self._executor, ["docker", "rm", "-f", container_name], 5)
                raise SandboxTimeoutError(
                    f"Build container {container_name} timed out after "
                    f"{self._policy.timeout_seconds}s."
                ) from exc

            if returncode != 0:
                raise SandboxSecurityError(
                    f"Isolated build container failed with exit code {returncode}: "
                    f"{log_text[:1000]}",
                    error_code="BUILD_CONTAINER_FAILED",
                )

            artifacts = await asyncio.to_thread(validate_build_output_dir, out_dir)
            duration_ms = max(1, int((time.perf_counter() - started) * 1000))
            return BuildRunnerOutcome(
                artifacts=artifacts,
                log_text=(
                    f"[docker_isolated] image={self._policy.image} "
                    f"isolation_verified=true duration_ms={duration_ms}\n{log_text}"
                ),
                sandbox_mode="docker_isolated",
                isolation_verified=True,
                build_image_version=self._policy.image,
                duration_ms=duration_ms,
                metadata={"container_name": container_name},
            )
        finally:
            await asyncio.to_thread(shutil.rmtree, base_tmp, True)


class LocalDevStubBuildRunner:
    """Explicitly unisolated development/test build stub; strictly blocked in production."""

    def __init__(
        self,
        *,
        policy: BuildPolicy,
        skip_subprocess_in_tests: bool = False,
    ) -> None:
        self._policy = policy
        self._skip_subprocess_in_tests = skip_subprocess_in_tests

    async def execute(
        self,
        *,
        build_id: UUID,
        input_files: dict[str, bytes],
        workspace_root: Path | None = None,
    ) -> BuildRunnerOutcome:
        """Validate all inputs/outputs strictly and produce a local-dev static bundle."""
        validated_inputs = validate_build_input_files(input_files)
        base_tmp = Path(
            await asyncio.to_thread(
                tempfile.mkdtemp,
                prefix="ff_devstub_",
                dir=str(workspace_root) if workspace_root else None,
            )
        )
        started = time.perf_counter()
        try:
            out_dir = base_tmp / "dist_out"
            out_dir.mkdir(parents=True, exist_ok=True)
            assets_dir = out_dir / "assets"
            assets_dir.mkdir(parents=True, exist_ok=True)

            # Deterministic CSP-safe static bundle preview when full Docker sandbox isn't present
            spec_bytes = validated_inputs.get("src/design-spec.json", b"{}")
            try:
                parsed_spec = json.loads(spec_bytes.decode("utf-8"))
                page_title = str(parsed_spec.get("page", {}).get("title") or "FrameForge Preview")
            except Exception:
                page_title = "FrameForge Preview"

            safe_title_json = json.dumps(page_title)
            css_content = (
                "body{font-family:system-ui,-apple-system,sans-serif;margin:0;"
                "background:#f8fafc;color:#0f172a;padding:2rem;}"
                ".ff-card{max-width:760px;margin:0 auto;background:#fff;border:1px solid #cbd5e1;"
                "border-radius:12px;padding:1.5rem;box-shadow:0 1px 3px rgba(0,0,0,.06);}"
                ".ff-badge{display:inline-block;padding:0.2rem 0.6rem;border-radius:999px;"
                "font-size:12px;background:#fef3c7;color:#92400e;margin-bottom:0.75rem;}"
            )
            js_content = (
                "const titleEl = document.getElementById('ff-title');\n"
                f"if (titleEl) titleEl.textContent = {safe_title_json};\n"
            )
            index_html = (
                "<!doctype html>\n"
                '<html lang="en">\n'
                "  <head>\n"
                '    <meta charset="UTF-8" />\n'
                '    <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n'
                "    <title>FrameForge Isolated Preview</title>\n"
                '    <link rel="stylesheet" href="./assets/preview.css" />\n'
                "  </head>\n"
                "  <body>\n"
                '    <main class="ff-card">\n'
                '      <span class="ff-badge">sandbox: local_dev_stub (unisolated)</span>\n'
                '      <h1 id="ff-title">FrameForge Preview</h1>\n'
                "      <p>Static artifact bundle published under isolated preview CSP.</p>\n"
                "    </main>\n"
                '    <script type="module" src="./assets/preview.js"></script>\n'
                "  </body>\n"
                "</html>\n"
            )
            (assets_dir / "preview.css").write_text(css_content, encoding="utf-8")
            (assets_dir / "preview.js").write_text(js_content, encoding="utf-8")
            (out_dir / "index.html").write_text(index_html, encoding="utf-8")

            artifacts = await asyncio.to_thread(validate_build_output_dir, out_dir)
            duration_ms = max(1, int((time.perf_counter() - started) * 1000))
            return BuildRunnerOutcome(
                artifacts=artifacts,
                log_text=(
                    f"[local_dev_stub] build_id={build_id} isolation_verified=false "
                    "WARNING: non-production stub used (blocked in production)."
                ),
                sandbox_mode="local_dev_stub",
                isolation_verified=False,
                build_image_version=f"{self._policy.image}+dev-stub",
                duration_ms=duration_ms,
                metadata={"stub": True},
            )
        finally:
            await asyncio.to_thread(shutil.rmtree, base_tmp, True)


def get_build_runner(settings: Settings) -> BuildSandboxPort:
    """Resolve build runner cleanly and fail closed when production lacks container isolation."""
    policy = BuildPolicy(
        image=settings.build_sandbox_image,
        timeout_seconds=settings.build_timeout_seconds,
        cpus=settings.build_cpus,
        memory_limit=settings.build_memory_limit,
        pids_limit=settings.build_pids_limit,
    )
    if settings.build_runner_mode == "docker_isolated":
        if shutil.which("docker") is None:
            raise SandboxBlockedError(
                "Docker CLI is unavailable in this container; isolated build sandbox is blocked.",
                error_code="DOCKER_RUNTIME_UNAVAILABLE",
            )
        return DockerSandboxBuildRunner(policy=policy)

    if settings.environment == "production":
        raise SandboxBlockedError(
            "Production build execution is blocked without BUILD_RUNNER_MODE=docker_isolated.",
            error_code="PRODUCTION_SANDBOX_BLOCKED",
        )
    return LocalDevStubBuildRunner(policy=policy)
