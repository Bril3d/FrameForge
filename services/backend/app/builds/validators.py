from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ALLOWED_BUILD_INPUT_PATHS = frozenset({"index.html", "src/App.tsx", "src/design-spec.json"})
ALLOWED_BUILD_OUTPUT_EXTENSIONS = frozenset(
    {".html", ".js", ".css", ".json", ".txt", ".woff2", ".png", ".webp"}
)

MAX_BUILD_INPUT_FILE_BYTES = 1024 * 1024
MAX_BUILD_INPUT_TOTAL_BYTES = 2 * 1024 * 1024
MAX_BUILD_OUTPUT_FILE_BYTES = 2 * 1024 * 1024
MAX_BUILD_OUTPUT_TOTAL_BYTES = 10 * 1024 * 1024
MAX_BUILD_OUTPUT_FILE_COUNT = 64


class SandboxSecurityError(ValueError):
    """Raised when build input/output paths, symlinks, or sizes violate policy."""

    def __init__(self, message: str, *, error_code: str = "BUILD_SECURITY_VIOLATION") -> None:
        super().__init__(message)
        self.error_code = error_code


@dataclass(frozen=True)
class ValidatedOutputArtifact:
    """Metadata and bytes for one validated build output file."""

    rel_path: str
    content: bytes
    sha256: str
    size_bytes: int


def _validate_safe_posix_relpath(raw_path: str) -> str:
    if not raw_path or "\x00" in raw_path or "\\" in raw_path or raw_path.startswith("/"):
        raise SandboxSecurityError(f"Unsafe build path: {raw_path!r}")
    pure = PurePosixPath(raw_path)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise SandboxSecurityError(f"Path traversal rejected: {raw_path!r}")
    for part in pure.parts:
        if part.startswith("."):
            raise SandboxSecurityError(f"Hidden dotfile rejected: {raw_path!r}")
    return pure.as_posix()


def validate_build_input_files(
    files: dict[str, bytes],
    *,
    max_file_bytes: int = MAX_BUILD_INPUT_FILE_BYTES,
    max_total_bytes: int = MAX_BUILD_INPUT_TOTAL_BYTES,
) -> dict[str, bytes]:
    """Validate untrusted generated inputs before staging into a build workspace."""
    if not files:
        raise SandboxSecurityError("Build input file set cannot be empty.")

    validated: dict[str, bytes] = {}
    total_bytes = 0
    for raw_path, payload in sorted(files.items()):
        rel = _validate_safe_posix_relpath(raw_path)
        if rel not in ALLOWED_BUILD_INPUT_PATHS:
            raise SandboxSecurityError(f"Disallowed build input file: {rel!r}")
        if not isinstance(payload, bytes):
            raise SandboxSecurityError(f"Build input payload must be bytes: {rel!r}")
        if len(payload) > max_file_bytes:
            raise SandboxSecurityError(f"Build input file exceeds limit: {rel!r}")
        total_bytes += len(payload)
        if total_bytes > max_total_bytes:
            raise SandboxSecurityError("Build input files exceed total byte budget.")
        validated[rel] = payload

    if "src/App.tsx" not in validated or "index.html" not in validated:
        raise SandboxSecurityError("Build inputs must include index.html and src/App.tsx.")
    return validated


def validate_build_output_dir(
    output_dir: Path,
    *,
    max_file_bytes: int = MAX_BUILD_OUTPUT_FILE_BYTES,
    max_total_bytes: int = MAX_BUILD_OUTPUT_TOTAL_BYTES,
    max_files: int = MAX_BUILD_OUTPUT_FILE_COUNT,
) -> list[ValidatedOutputArtifact]:
    """Walk build output directory safely, refusing symlinks, escapes, and oversize artifacts."""
    root = output_dir.resolve()
    if not root.is_dir():
        raise SandboxSecurityError("Build output directory does not exist.")

    artifacts: list[ValidatedOutputArtifact] = []
    total_bytes = 0

    def _walk(current: Path) -> None:
        nonlocal total_bytes
        for entry in sorted(current.iterdir(), key=lambda p: p.name):
            if entry.is_symlink():
                raise SandboxSecurityError(f"Symlink rejected in build output: {entry.name}")
            if entry.is_dir():
                if entry.name.startswith(".") or entry.name == "node_modules":
                    raise SandboxSecurityError(
                        f"Disallowed directory in build output: {entry.name}"
                    )
                _walk(entry)
                continue
            if not entry.is_file():
                raise SandboxSecurityError(f"Non-regular file in build output: {entry.name}")

            resolved = entry.resolve()
            if not resolved.is_relative_to(root):
                raise SandboxSecurityError("Build output path escaped workspace boundary.")

            rel = _validate_safe_posix_relpath(entry.relative_to(output_dir).as_posix())
            ext = PurePosixPath(rel).suffix.lower()
            if ext not in ALLOWED_BUILD_OUTPUT_EXTENSIONS:
                raise SandboxSecurityError(f"Disallowed build output extension: {rel!r}")

            raw = entry.read_bytes()
            if len(raw) > max_file_bytes:
                raise SandboxSecurityError(f"Build output file exceeds limit: {rel!r}")
            total_bytes += len(raw)
            if total_bytes > max_total_bytes:
                raise SandboxSecurityError("Build output exceeds total byte limit.")

            artifacts.append(
                ValidatedOutputArtifact(
                    rel_path=rel,
                    content=raw,
                    sha256=hashlib.sha256(raw).hexdigest(),
                    size_bytes=len(raw),
                )
            )
            if len(artifacts) > max_files:
                raise SandboxSecurityError("Build output exceeds maximum file count.")

    _walk(output_dir)
    if not any(item.rel_path == "index.html" for item in artifacts):
        raise SandboxSecurityError("Build output did not produce index.html.")
    return artifacts
