from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.builds.docker_runner import (
    BuildPolicy,
    DockerSandboxBuildRunner,
    LocalDevStubBuildRunner,
    SandboxBlockedError,
    SandboxSecurityError,
    SandboxTimeoutError,
    get_build_runner,
)
from app.builds.validators import (
    validate_build_input_files,
    validate_build_output_dir,
)
from app.core.config import Settings


def test_docker_command_enforces_hardened_isolation_flags(tmp_path: Path) -> None:
    policy = BuildPolicy(
        image="frameforge-build-sandbox:1.0",
        timeout_seconds=45,
        cpus="1.0",
        memory_limit="512m",
        pids_limit=64,
    )
    runner = DockerSandboxBuildRunner(policy=policy)
    in_dir = tmp_path / "src_in"
    out_dir = tmp_path / "dist_out"
    in_dir.mkdir()
    out_dir.mkdir()

    cmd = runner.build_docker_run_command(
        container_name="ff-build-test-1",
        input_dir=in_dir,
        output_dir=out_dir,
    )
    joined = " ".join(cmd)

    assert cmd[:3] == ["docker", "run", "--rm"]
    assert "--init" in cmd
    assert "--network" in cmd and cmd[cmd.index("--network") + 1] == "none"
    assert "--cap-drop" in cmd and cmd[cmd.index("--cap-drop") + 1] == "ALL"
    assert "--security-opt" in cmd and "no-new-privileges:true" in cmd
    assert "--read-only" in cmd
    assert "--user" in cmd and cmd[cmd.index("--user") + 1] == "65534:65534"
    assert "--pids-limit" in cmd and cmd[cmd.index("--pids-limit") + 1] == "64"
    assert "--memory" in cmd and cmd[cmd.index("--memory") + 1] == "512m"
    assert "--memory-swap" in cmd and cmd[cmd.index("--memory-swap") + 1] == "512m"
    assert "--cpus" in cmd and cmd[cmd.index("--cpus") + 1] == "1.0"
    assert "noexec" in joined and "nosuid" in joined and "nodev" in joined
    assert f"src={in_dir},dst=/workspace/src_in,readonly" in joined
    assert f"src={out_dir},dst=/workspace/dist_out" in joined

    # Never mount docker socket or pass app secrets into build job container
    assert "docker.sock" not in joined
    for forbidden_secret in (
        "DATABASE_URL",
        "GEMINI_API_KEY",
        "BETTER_AUTH_SECRET",
        "S3_SECRET_ACCESS_KEY",
        "PREVIEW_SIGNING_SECRET",
    ):
        assert forbidden_secret not in joined


def test_production_blocks_local_dev_stub() -> None:
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            build_runner_mode="local_dev_stub",
            preview_origin="https://preview.frameforge-usercontent.example",
            app_origins=["https://app.frameforge.example"],
        )

    prod_stub_settings = Settings.model_construct(
        environment="production",
        build_runner_mode="local_dev_stub",
        preview_origin="https://preview.frameforge-usercontent.example",
        app_origins=["https://app.frameforge.example"],
        build_sandbox_image="frameforge-build-sandbox:1.0",
        build_timeout_seconds=60,
        build_cpus="1.0",
        build_memory_limit="512m",
        build_pids_limit=64,
    )
    with pytest.raises(SandboxBlockedError) as exc_info:
        get_build_runner(prod_stub_settings)
    assert exc_info.value.error_code == "PRODUCTION_SANDBOX_BLOCKED"

    dev_stub_settings = Settings(
        environment="development",
        build_runner_mode="local_dev_stub",
    )
    runner = get_build_runner(dev_stub_settings)
    assert isinstance(runner, LocalDevStubBuildRunner)


@pytest.mark.parametrize(
    "bad_path",
    [
        "../escape.tsx",
        "src/../../secret.ts",
        "/etc/passwd",
        "src\\App.tsx",
        "package.json",
        "package-lock.json",
        "vite.config.ts",
        "node_modules/evil/index.js",
        ".env",
        ".env.production",
        "src/evil.sh",
    ],
)
def test_rejects_path_traversal_and_disallowed_build_inputs(bad_path: str) -> None:
    with pytest.raises(SandboxSecurityError):
        validate_build_input_files({bad_path: b"console.log(1)"})


def test_rejects_symlinks_and_oversized_files_on_input_and_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    huge_payload = b"x" * (2 * 1024 * 1024)
    with pytest.raises(SandboxSecurityError):
        validate_build_input_files({"src/App.tsx": huge_payload}, max_file_bytes=1024 * 1024)

    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html></html>", encoding="utf-8")

    # Test real symlink or simulate symlink traversal inside output dir
    secret_target = tmp_path / "host_secret.txt"
    secret_target.write_text("SECRET", encoding="utf-8")
    symlink_path = dist_dir / "leak.html"
    try:
        symlink_path.symlink_to(secret_target)
        created_symlink = True
    except OSError:
        created_symlink = False

    if created_symlink:
        with pytest.raises(SandboxSecurityError):
            validate_build_output_dir(dist_dir)
    else:
        # Windows without Developer Mode may disallow symlink creation; verify dotfile and
        # simulated symlink detection directly.
        (dist_dir / ".env").write_text("SECRET=1", encoding="utf-8")
        with pytest.raises(SandboxSecurityError):
            validate_build_output_dir(dist_dir)

    orig_is_symlink = Path.is_symlink

    def fake_symlink(path_obj: Path) -> bool:
        if path_obj.name == "index.html":
            return True
        return orig_is_symlink(path_obj)

    monkeypatch.setattr(Path, "is_symlink", fake_symlink)
    with pytest.raises(SandboxSecurityError):
        validate_build_output_dir(dist_dir)


@pytest.mark.asyncio
async def test_build_timeout_kills_execution(tmp_path: Path) -> None:
    killed_containers: list[str] = []

    def slow_executor(cmd: list[str], timeout_seconds: int) -> tuple[int, str]:
        if cmd[:2] == ["docker", "rm"]:
            killed_containers.append(cmd[-1])
            return 0, "removed"
        raise TimeoutError(f"Simulated timeout after {timeout_seconds}s")

    runner = DockerSandboxBuildRunner(
        policy=BuildPolicy(image="frameforge-build-sandbox:1.0", timeout_seconds=1),
        command_executor=slow_executor,
    )
    with pytest.raises(SandboxTimeoutError) as exc_info:
        await runner.execute(
            build_id=uuid4(),
            input_files={
                "index.html": b"<!doctype html><html><body></body></html>",
                "src/App.tsx": b"export default function App() { return null; }\n",
                "src/design-spec.json": b"{}",
            },
            workspace_root=tmp_path,
        )

    assert exc_info.value.error_code == "BUILD_TIMEOUT"
    assert len(killed_containers) == 1
