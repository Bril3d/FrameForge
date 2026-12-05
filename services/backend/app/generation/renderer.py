from __future__ import annotations

import hashlib
import html
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from app.domain.design_spec import (
    ALLOWLISTED_COMPONENTS,
    DesignSpec,
)
from app.generation.interfaces import GENERATOR_VERSION

_RESERVED_FILENAMES = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        "com1",
        "lpt1",
        ".env",
        ".env.local",
        ".env.production",
    }
)
_IGNORED_TEMPLATE_DIRS = frozenset({"node_modules", "dist", ".git", ".vite"})
_ALLOWED_TEMPLATE_EXTENSIONS = frozenset({".json", ".ts", ".tsx", ".css", ".html"})
_MAX_TOTAL_RENDER_BYTES = 2 * 1024 * 1024

_FORBIDDEN_OUTPUT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("dangerouslySetInnerHTML", re.compile(r"dangerouslySetInnerHTML", re.IGNORECASE)),
    ("eval_call", re.compile(r"\beval\s*\(", re.IGNORECASE)),
    ("new_Function", re.compile(r"\bnew\s+Function\s*\(", re.IGNORECASE)),
    ("script_tag", re.compile(r"<\s*/?\s*script\b", re.IGNORECASE)),
    ("javascript_uri", re.compile(r"javascript\s*:", re.IGNORECASE)),
    ("inline_handler", re.compile(r"\bon(?:click|load|error|mouseover|focus)\s*=", re.IGNORECASE)),
    ("inline_style_prop", re.compile(r"\bstyle\s*=\s*\{\{", re.IGNORECASE)),
)


class RenderSecurityError(ValueError):
    """Raised when a rendered template path or generated artifact fails security checks."""


@dataclass(frozen=True)
class RenderResult:
    """Deterministic React + TypeScript + Tailwind template render bundle."""

    app_tsx: str
    design_spec_json: str
    files: dict[str, bytes]
    manifest: dict[str, Any]


def _default_template_dir() -> Path:
    env_dir = os.getenv("REACT_TEMPLATE_DIR")
    if env_dir:
        candidate = Path(env_dir)
        if candidate.is_dir():
            return candidate

    docker_dir = Path("/templates/react-page")
    if docker_dir.is_dir():
        return docker_dir

    current = Path(__file__).resolve()
    for parent in current.parents:
        candidate = parent / "templates" / "react-page"
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError("Could not locate fixed templates/react-page directory.")


def _jsx_expr(value: Any) -> str:
    """Serialize any primitive/list/dict prop safely inside a JSX `{...}` expression."""
    serialized = json.dumps(value, ensure_ascii=True, separators=(",", ": "))
    return f"{{{serialized}}}"


def _collect_component_names(node: Any, used: set[str]) -> None:
    node_type = getattr(node, "type", None)
    if node_type:
        if node_type not in ALLOWLISTED_COMPONENTS:
            raise RenderSecurityError(f"Component type {node_type!r} is not allowlisted.")
        used.add(str(node_type))
    for child in getattr(node, "children", None) or []:
        _collect_component_names(child, used)


def _render_node_tsx(node: Any, spec: DesignSpec, indent_level: int = 2) -> str:
    """Deterministically render a validated DesignSpec node tree into JSX."""
    pad = " " * (indent_level * 2)
    node_type = node.type

    if node_type == "Page":
        tokens_payload = {
            "surface": spec.tokens.surface,
            "accent": spec.tokens.accent,
            "radius": spec.tokens.radius,
            "fontFamily": spec.tokens.font_family,
            "density": spec.tokens.density,
            "themeMode": spec.page.theme_mode,
        }
        props = [
            f"maxWidth={_jsx_expr(node.max_width)}",
            f"padding={_jsx_expr(node.padding)}",
            f"tokens={_jsx_expr(tokens_payload)}",
        ]
        children_src = "\n".join(
            _render_node_tsx(child, spec, indent_level + 1) for child in node.children
        )
        props_block = "\n".join(f"{pad}  {prop}" for prop in props)
        if not children_src:
            return f"{pad}<Page\n{props_block}\n{pad}/>"
        return f"{pad}<Page\n{props_block}\n{pad}>\n{children_src}\n{pad}</Page>"

    if node_type == "Section":
        props = [
            f"id={_jsx_expr(node.id)}",
            f"background={_jsx_expr(node.background)}",
            f"spacing={_jsx_expr(node.spacing)}",
        ]
        return _render_container_jsx("Section", props, node.children, spec, indent_level)

    if node_type == "Container":
        props = [
            f"maxWidth={_jsx_expr(node.max_width)}",
            f"align={_jsx_expr(node.align)}",
        ]
        return _render_container_jsx("Container", props, node.children, spec, indent_level)

    if node_type == "Stack":
        props = [
            f"direction={_jsx_expr(node.direction)}",
            f"gap={_jsx_expr(node.gap)}",
            f"align={_jsx_expr(node.align)}",
            f"justify={_jsx_expr(node.justify)}",
            f"wrap={_jsx_expr(node.wrap)}",
        ]
        return _render_container_jsx("Stack", props, node.children, spec, indent_level)

    if node_type == "Grid":
        props = [
            f"columns={_jsx_expr(node.columns)}",
            f"mobileColumns={_jsx_expr(node.mobile_columns)}",
            f"tabletColumns={_jsx_expr(node.tablet_columns)}",
            f"gap={_jsx_expr(node.gap)}",
        ]
        return _render_container_jsx("Grid", props, node.children, spec, indent_level)

    if node_type == "Card":
        props = [
            f"variant={_jsx_expr(node.variant)}",
            f"padding={_jsx_expr(node.padding)}",
        ]
        if node.title is not None:
            props.append(f"title={_jsx_expr(node.title)}")
        if node.subtitle is not None:
            props.append(f"subtitle={_jsx_expr(node.subtitle)}")
        return _render_container_jsx("Card", props, node.children, spec, indent_level)

    if node_type == "Navbar":
        links = [{"label": link.label, "href": link.href} for link in node.links]
        props = [
            f"brandName={_jsx_expr(node.brand_name)}",
            f"brandHref={_jsx_expr(node.brand_href)}",
            f"links={_jsx_expr(links)}",
            f"sticky={_jsx_expr(node.sticky)}",
        ]
        if node.cta_label is not None:
            props.append(f"ctaLabel={_jsx_expr(node.cta_label)}")
        if node.cta_href is not None:
            props.append(f"ctaHref={_jsx_expr(node.cta_href)}")
        return _render_leaf_jsx("Navbar", props, indent_level)

    if node_type == "Hero":
        props = [
            f"heading={_jsx_expr(node.heading)}",
            f"align={_jsx_expr(node.align)}",
        ]
        for attr, prop_name in (
            ("eyebrow", "eyebrow"),
            ("subheading", "subheading"),
            ("primary_cta_label", "primaryCtaLabel"),
            ("primary_cta_href", "primaryCtaHref"),
            ("secondary_cta_label", "secondaryCtaLabel"),
            ("secondary_cta_href", "secondaryCtaHref"),
            ("image_asset_ref", "imageAssetRef"),
            ("image_alt", "imageAlt"),
        ):
            val = getattr(node, attr)
            if val is not None:
                props.append(f"{prop_name}={_jsx_expr(val)}")
        return _render_leaf_jsx("Hero", props, indent_level)

    if node_type == "Text":
        props = [
            f"content={_jsx_expr(node.content)}",
            f"variant={_jsx_expr(node.variant)}",
            f"tone={_jsx_expr(node.tone)}",
            f"align={_jsx_expr(node.align)}",
        ]
        return _render_leaf_jsx("Text", props, indent_level)

    if node_type == "Button":
        props = [
            f"label={_jsx_expr(node.label)}",
            f"variant={_jsx_expr(node.variant)}",
            f"size={_jsx_expr(node.size)}",
            f"disabled={_jsx_expr(node.disabled)}",
        ]
        if node.href is not None:
            props.append(f"href={_jsx_expr(node.href)}")
        return _render_leaf_jsx("Button", props, indent_level)

    if node_type == "Image":
        props = [
            f"assetRef={_jsx_expr(node.asset_ref)}",
            f"alt={_jsx_expr(node.alt)}",
            f"aspectRatio={_jsx_expr(node.aspect_ratio)}",
            f"rounded={_jsx_expr(node.rounded)}",
        ]
        return _render_leaf_jsx("Image", props, indent_level)

    if node_type == "Input":
        props = [
            f"label={_jsx_expr(node.label)}",
            f"name={_jsx_expr(node.name)}",
            f"inputType={_jsx_expr(node.input_type)}",
            f"required={_jsx_expr(node.required)}",
        ]
        if node.placeholder is not None:
            props.append(f"placeholder={_jsx_expr(node.placeholder)}")
        return _render_leaf_jsx("Input", props, indent_level)

    if node_type == "Badge":
        props = [
            f"label={_jsx_expr(node.label)}",
            f"tone={_jsx_expr(node.tone)}",
        ]
        return _render_leaf_jsx("Badge", props, indent_level)

    if node_type == "Divider":
        props = [
            f"orientation={_jsx_expr(node.orientation)}",
            f"spacing={_jsx_expr(node.spacing)}",
        ]
        return _render_leaf_jsx("Divider", props, indent_level)

    if node_type == "Footer":
        links = [{"label": link.label, "href": link.href} for link in node.links]
        props = [
            f"copyrightText={_jsx_expr(node.copyright_text)}",
            f"links={_jsx_expr(links)}",
        ]
        return _render_leaf_jsx("Footer", props, indent_level)

    raise RenderSecurityError(f"Unsupported component type: {node_type}")


def _render_leaf_jsx(tag: str, props: list[str], indent_level: int) -> str:
    pad = " " * (indent_level * 2)
    props_block = "\n".join(f"{pad}  {prop}" for prop in props)
    return f"{pad}<{tag}\n{props_block}\n{pad}/>"


def _render_container_jsx(
    tag: str,
    props: list[str],
    children: list[Any],
    spec: DesignSpec,
    indent_level: int,
) -> str:
    pad = " " * (indent_level * 2)
    props_block = "\n".join(f"{pad}  {prop}" for prop in props)
    if not children:
        return f"{pad}<{tag}\n{props_block}\n{pad}/>"
    children_src = "\n".join(_render_node_tsx(child, spec, indent_level + 1) for child in children)
    return f"{pad}<{tag}\n{props_block}\n{pad}>\n{children_src}\n{pad}</{tag}>"


class DeterministicReactRenderer:
    """Deterministically map a validated DesignSpec into the fixed React template."""

    def __init__(self, template_dir: Path | str | None = None) -> None:
        self._template_dir = (
            Path(template_dir) if template_dir is not None else _default_template_dir()
        )
        if not self._template_dir.is_dir():
            raise FileNotFoundError(
                f"React template directory does not exist: {self._template_dir}"
            )

    @staticmethod
    def validate_relative_output_path(relative_path: str) -> str:
        """Validate generated template output paths against traversal, symlinks, and secrets."""
        if not relative_path or "\\" in relative_path or relative_path.startswith("/"):
            raise RenderSecurityError(f"Invalid relative output path: {relative_path!r}")
        pure = PurePosixPath(relative_path)
        if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
            raise RenderSecurityError(f"Unsafe path traversal in output path: {relative_path!r}")
        lowered_parts = [part.lower() for part in pure.parts]
        for part in lowered_parts:
            if part in _RESERVED_FILENAMES or part.startswith(".env"):
                raise RenderSecurityError(
                    f"Reserved or sensitive output filename: {relative_path!r}"
                )
        if pure.suffix.lower() not in _ALLOWED_TEMPLATE_EXTENSIONS:
            raise RenderSecurityError(
                f"Disallowed file extension in output path: {relative_path!r}"
            )
        return pure.as_posix()

    def _load_static_template_files(self) -> dict[str, bytes]:
        files: dict[str, bytes] = {}
        total_bytes = 0
        for path in sorted(self._template_dir.rglob("*")):
            if path.is_symlink():
                raise RenderSecurityError(f"Symlink detected inside template directory: {path}")
            rel = path.relative_to(self._template_dir).as_posix()
            parts = PurePosixPath(rel).parts
            if any(part in _IGNORED_TEMPLATE_DIRS for part in parts):
                continue
            if path.is_dir():
                continue
            clean_rel = self.validate_relative_output_path(rel)
            if clean_rel in {"src/App.tsx", "src/design-spec.json"}:
                continue
            raw = path.read_bytes()
            total_bytes += len(raw)
            if total_bytes > _MAX_TOTAL_RENDER_BYTES:
                raise RenderSecurityError("Template bundle exceeds maximum allowed byte budget.")
            files[clean_rel] = raw
        if "package.json" not in files or "src/components/registry.tsx" not in files:
            raise RenderSecurityError("Fixed React template is missing required files.")
        return files

    @staticmethod
    def _assert_safe_generated_source(rel_path: str, content: str) -> None:
        if rel_path.endswith((".tsx", ".ts")):
            for line in content.splitlines():
                stripped = line.strip()
                if (
                    rel_path == "src/App.tsx"
                    and stripped.startswith("import ")
                    and "'./components/registry'" not in stripped
                ):
                    raise RenderSecurityError(f"Disallowed import in src/App.tsx: {stripped}")
        content_to_scan = content
        if rel_path == "index.html":
            content_to_scan = content.replace(
                '<script type="module" src="/src/main.tsx"></script>',
                "",
                1,
            )
        for pattern_name, pattern in _FORBIDDEN_OUTPUT_PATTERNS:
            if pattern.search(content_to_scan):
                raise RenderSecurityError(
                    f"Rendered output {rel_path} violated static rule {pattern_name}."
                )

    def render(self, spec: DesignSpec) -> RenderResult:
        """Render a validated DesignSpec deterministically into fixed React template files."""
        validated = DesignSpec.model_validate(spec)
        used_components: set[str] = set()
        _collect_component_names(validated.root, used_components)
        sorted_imports = ", ".join(sorted(used_components))

        app_tsx = (
            f"import {{ {sorted_imports} }} from './components/registry';\n\n"
            "export default function App() {\n"
            "  return (\n"
            f"{_render_node_tsx(validated.root, validated, indent_level=2)}\n"
            "  );\n"
            "}\n"
        )
        self._assert_safe_generated_source("src/App.tsx", app_tsx)

        design_spec_json = (
            json.dumps(validated.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
        )

        files = self._load_static_template_files()
        safe_title = html.escape(validated.page.title, quote=True)
        safe_lang = html.escape(validated.page.language, quote=True)
        index_html = (
            "<!doctype html>\n"
            f'<html lang="{safe_lang}">\n'
            "  <head>\n"
            '    <meta charset="UTF-8" />\n'
            '    <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n'
            f"    <title>{safe_title}</title>\n"
            "  </head>\n"
            '  <body class="antialiased">\n'
            '    <div id="root"></div>\n'
            '    <script type="module" src="/src/main.tsx"></script>\n'
            "  </body>\n"
            "</html>\n"
        )
        self._assert_safe_generated_source("index.html", index_html)

        files["index.html"] = index_html.encode("utf-8")
        files["src/App.tsx"] = app_tsx.encode("utf-8")
        files["src/design-spec.json"] = design_spec_json.encode("utf-8")

        ordered_files = dict(sorted(files.items(), key=lambda item: item[0]))
        total_bytes = sum(len(content) for content in ordered_files.values())
        if total_bytes > _MAX_TOTAL_RENDER_BYTES:
            raise RenderSecurityError("Rendered bundle exceeds maximum allowed total size.")

        manifest_files = {
            rel_path: {
                "sha256": hashlib.sha256(content).hexdigest(),
                "size_bytes": len(content),
            }
            for rel_path, content in ordered_files.items()
        }
        manifest = {
            "generator_version": GENERATOR_VERSION,
            "spec_schema_version": validated.schema_version,
            "file_count": len(ordered_files),
            "total_bytes": total_bytes,
            "files": manifest_files,
        }
        return RenderResult(
            app_tsx=app_tsx,
            design_spec_json=design_spec_json,
            files=ordered_files,
            manifest=manifest,
        )
