import io
import zipfile

import pytest

from app.builds.exporter import ExportSecurityError, build_safe_zip_bytes


def test_zip_export_includes_only_approved_files_and_validates_archive() -> None:
    files = {
        "package.json": b'{"name":"frameforge-generated-page"}',
        "package-lock.json": b'{"lockfileVersion":3}',
        "index.html": b"<!doctype html><html></html>",
        "src/App.tsx": b"export default function App() { return null; }\n",
        "src/components/registry.tsx": b"export function Page() { return null; }\n",
        "src/design-spec.json": b'{"schema_version":"1.0"}',
    }
    archive_bytes, included = build_safe_zip_bytes(files)

    assert included == sorted(files.keys())
    with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as zf:
        assert sorted(zf.namelist()) == sorted(files.keys())
        for name in zf.namelist():
            assert not name.startswith("/")
            assert ".." not in name
        assert zf.read("src/App.tsx") == files["src/App.tsx"]


@pytest.mark.parametrize(
    "bad_name",
    [
        ".env",
        ".env.local",
        "config/secrets.pem",
        "tls/server.key",
        "node_modules/vite/index.js",
        "dist/assets/index.js",
        ".git/HEAD",
        "build.log",
        "../outside.txt",
        "/abs/path.txt",
        ".vite/cache.json",
    ],
)
def test_zip_export_rejects_secrets_caches_logs_and_traversal(bad_name: str) -> None:
    with pytest.raises(ExportSecurityError):
        build_safe_zip_bytes(
            {
                "src/App.tsx": b"export default function App() { return null; }\n",
                bad_name: b"forbidden",
            }
        )


def test_zip_export_rejects_huge_payloads() -> None:
    with pytest.raises(ExportSecurityError):
        build_safe_zip_bytes(
            {"src/App.tsx": b"a" * (6 * 1024 * 1024)},
            max_total_bytes=5 * 1024 * 1024,
        )
