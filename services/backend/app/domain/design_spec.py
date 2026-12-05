from __future__ import annotations

import re
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

DESIGN_SPEC_SCHEMA_VERSION = "1.0"

ALLOWLISTED_COMPONENTS: tuple[str, ...] = (
    "Page",
    "Section",
    "Container",
    "Stack",
    "Grid",
    "Navbar",
    "Hero",
    "Card",
    "Text",
    "Button",
    "Image",
    "Input",
    "Badge",
    "Divider",
    "Footer",
)

MAX_SPEC_DEPTH = 8
MAX_TOTAL_NODES = 120
MAX_CHILDREN_PER_NODE = 24

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SLUG_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{0,63}$")
_PLACEHOLDER_REF_RE = re.compile(r"^placeholder:[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
_LOCAL_ASSET_REF_RE = re.compile(r"^/assets/[a-zA-Z0-9][a-zA-Z0-9_./-]{0,120}$")
_DANGEROUS_TEXT_RE = re.compile(
    r"(?:<\s*/?\s*script\b|dangerouslySetInnerHTML|javascript\s*:|\bon(?:error|load|click|mouseover|focus)\s*=|\beval\s*\(|\bnew\s+Function\s*\(|<\s*img\b[^>]*\bon\w+\s*=)",
    re.IGNORECASE,
)


def _validate_safe_text(value: str) -> str:
    """Reject control characters and active HTML/script injection constructs in display strings."""
    if _CONTROL_CHAR_RE.search(value):
        raise ValueError("Text contains disallowed control characters.")
    if _DANGEROUS_TEXT_RE.search(value):
        raise ValueError("Text contains disallowed active HTML or script constructs.")
    return value


def _validate_safe_slug(value: str) -> str:
    """Ensure HTML/component identifiers and form field names are clean slugs."""
    if not _SLUG_RE.fullmatch(value):
        raise ValueError("Identifier must match ^[a-zA-Z][a-zA-Z0-9_-]{0,63}$.")
    return value


def _validate_safe_href(value: str) -> str:
    """Permit only safe relative paths, hash anchors, mailto, or HTTPS links."""
    if _CONTROL_CHAR_RE.search(value) or any(ch in value for ch in ("\n", "\r", "\t")):
        raise ValueError("Href contains disallowed whitespace or control characters.")
    trimmed = value.strip()
    compact = re.sub(r"\s+", "", trimmed).lower()
    for forbidden in ("javascript:", "data:", "vbscript:", "file:", "blob:"):
        if compact.startswith(forbidden):
            raise ValueError(f"Disallowed URL scheme in href: {forbidden}")
    if trimmed == "/":
        return trimmed
    if trimmed.startswith("#"):
        if len(trimmed) < 2 or not _SLUG_RE.fullmatch(trimmed[1:]):
            raise ValueError("Hash href must reference a valid slug.")
        return trimmed
    if trimmed.startswith("/"):
        if trimmed.startswith("//") or ".." in trimmed:
            raise ValueError("Protocol-relative or traversal paths are disallowed.")
        return trimmed
    if trimmed.lower().startswith("mailto:"):
        addr = trimmed[7:]
        if "@" not in addr or " " in addr:
            raise ValueError("Invalid mailto link target.")
        return trimmed
    if trimmed.lower().startswith("https://"):
        if len(trimmed) <= 8 or " " in trimmed:
            raise ValueError("Invalid HTTPS URL.")
        return trimmed
    raise ValueError("Href must use https://, /, #, or mailto:.")


def _validate_safe_image_ref(value: str) -> str:
    """Permit only placeholder refs, relative /assets/ paths, or approved asset:<uuid> refs."""
    if _CONTROL_CHAR_RE.search(value) or any(ch in value for ch in ("\n", "\r", "\t")):
        raise ValueError("Asset reference contains disallowed control characters.")
    trimmed = value.strip()
    if ".." in trimmed:
        raise ValueError("Asset reference must not contain path traversal.")
    if _PLACEHOLDER_REF_RE.fullmatch(trimmed):
        return trimmed
    if _LOCAL_ASSET_REF_RE.fullmatch(trimmed):
        return trimmed
    if trimmed.startswith("asset:"):
        raw_uuid = trimmed[6:]
        UUID(raw_uuid)
        return f"asset:{UUID(raw_uuid)}"
    raise ValueError("Image asset_ref must be placeholder:<slug>, /assets/<path>, or asset:<uuid>.")


SafeText = Annotated[str, AfterValidator(_validate_safe_text)]
SafeSlug = Annotated[str, AfterValidator(_validate_safe_slug)]
SafeHref = Annotated[str, AfterValidator(_validate_safe_href)]
SafeImageRef = Annotated[str, AfterValidator(_validate_safe_image_ref)]


class StrictSpecModel(BaseModel):
    """Base model forbidding unknown keys and stripping accidental whitespace."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ResponsiveBehavior(StrictSpecModel):
    """Typed responsive visibility and layout adaptation hints."""

    hide_on: list[Literal["mobile", "tablet", "desktop"]] = Field(
        default_factory=list, max_length=2
    )
    mobile_direction: Literal["column", "row"] | None = None
    desktop_columns: int | None = Field(default=None, ge=1, le=6)


class DesignPageMetadata(StrictSpecModel):
    """Document-level metadata for the generated React page."""

    title: SafeText = Field(min_length=1, max_length=120)
    description: SafeText = Field(default="", max_length=280)
    language: Literal["en", "fr", "es", "de"] = "en"
    theme_mode: Literal["light", "dark"] = "light"


class DesignViewport(StrictSpecModel):
    """Target viewport dimensions and primary breakpoint."""

    width: int = Field(default=1440, ge=320, le=2560)
    height: int = Field(default=900, ge=480, le=4000)
    breakpoint: Literal["mobile", "tablet", "desktop"] = "desktop"


class DesignTokens(StrictSpecModel):
    """Allowlisted theme tokens replacing freeform CSS strings."""

    surface: Literal["white", "slate", "zinc", "stone", "ink"] = "slate"
    accent: Literal["indigo", "blue", "emerald", "amber", "rose", "slate"] = "indigo"
    radius: Literal["none", "sm", "md", "lg", "full"] = "md"
    font_family: Literal["sans", "serif", "mono"] = "sans"
    density: Literal["compact", "comfortable", "spacious"] = "comfortable"


class NavLinkItem(StrictSpecModel):
    """Typed navigation or footer link."""

    label: SafeText = Field(min_length=1, max_length=40)
    href: SafeHref = Field(min_length=1, max_length=300)


class TextNode(StrictSpecModel):
    """Allowlisted typography leaf node."""

    type: Literal["Text"] = "Text"
    content: SafeText = Field(min_length=1, max_length=1000)
    variant: Literal["h1", "h2", "h3", "h4", "body", "lead", "muted", "caption"] = "body"
    tone: Literal["default", "muted", "accent", "inverse"] = "default"
    align: Literal["left", "center", "right"] = "left"
    responsive: ResponsiveBehavior | None = None


class ButtonNode(StrictSpecModel):
    """Allowlisted action or link button."""

    type: Literal["Button"] = "Button"
    label: SafeText = Field(min_length=1, max_length=60)
    variant: Literal["primary", "secondary", "outline", "ghost"] = "primary"
    size: Literal["sm", "md", "lg"] = "md"
    href: SafeHref | None = Field(default=None, max_length=300)
    disabled: bool = False
    responsive: ResponsiveBehavior | None = None


class ImageNode(StrictSpecModel):
    """Allowlisted visual media node referencing approved assets only."""

    type: Literal["Image"] = "Image"
    asset_ref: SafeImageRef = Field(min_length=1, max_length=160)
    alt: SafeText = Field(min_length=1, max_length=160)
    aspect_ratio: Literal["auto", "square", "video", "portrait"] = "video"
    rounded: Literal["none", "sm", "md", "lg", "full"] = "md"
    responsive: ResponsiveBehavior | None = None


class InputNode(StrictSpecModel):
    """Allowlisted static form field (no inline handlers or scripts)."""

    type: Literal["Input"] = "Input"
    label: SafeText = Field(min_length=1, max_length=60)
    name: SafeSlug
    input_type: Literal["text", "email", "search", "password", "number"] = "text"
    placeholder: SafeText | None = Field(default=None, max_length=120)
    required: bool = False
    responsive: ResponsiveBehavior | None = None


class BadgeNode(StrictSpecModel):
    """Allowlisted status pill."""

    type: Literal["Badge"] = "Badge"
    label: SafeText = Field(min_length=1, max_length=40)
    tone: Literal["neutral", "accent", "success", "warning", "danger"] = "neutral"
    responsive: ResponsiveBehavior | None = None


class DividerNode(StrictSpecModel):
    """Allowlisted layout separator."""

    type: Literal["Divider"] = "Divider"
    orientation: Literal["horizontal", "vertical"] = "horizontal"
    spacing: Literal["sm", "md", "lg"] = "md"
    responsive: ResponsiveBehavior | None = None


class NavbarNode(StrictSpecModel):
    """Allowlisted top navigation bar."""

    type: Literal["Navbar"] = "Navbar"
    brand_name: SafeText = Field(min_length=1, max_length=60)
    brand_href: SafeHref = Field(default="/", max_length=300)
    links: list[NavLinkItem] = Field(default_factory=list, max_length=8)
    cta_label: SafeText | None = Field(default=None, min_length=1, max_length=40)
    cta_href: SafeHref | None = Field(default=None, max_length=300)
    sticky: bool = False
    responsive: ResponsiveBehavior | None = None


class HeroNode(StrictSpecModel):
    """Allowlisted hero banner section block."""

    type: Literal["Hero"] = "Hero"
    eyebrow: SafeText | None = Field(default=None, max_length=60)
    heading: SafeText = Field(min_length=1, max_length=160)
    subheading: SafeText | None = Field(default=None, max_length=360)
    align: Literal["left", "center"] = "left"
    primary_cta_label: SafeText | None = Field(default=None, min_length=1, max_length=40)
    primary_cta_href: SafeHref | None = Field(default=None, max_length=300)
    secondary_cta_label: SafeText | None = Field(default=None, min_length=1, max_length=40)
    secondary_cta_href: SafeHref | None = Field(default=None, max_length=300)
    image_asset_ref: SafeImageRef | None = Field(default=None, max_length=160)
    image_alt: SafeText | None = Field(default=None, max_length=160)
    responsive: ResponsiveBehavior | None = None


class FooterNode(StrictSpecModel):
    """Allowlisted page footer."""

    type: Literal["Footer"] = "Footer"
    copyright_text: SafeText = Field(min_length=1, max_length=120)
    links: list[NavLinkItem] = Field(default_factory=list, max_length=8)
    responsive: ResponsiveBehavior | None = None


class SectionNode(StrictSpecModel):
    """Allowlisted semantic section container."""

    type: Literal["Section"] = "Section"
    id: SafeSlug
    background: Literal["transparent", "subtle", "surface", "accent", "dark"] = "transparent"
    spacing: Literal["sm", "md", "lg", "xl"] = "md"
    children: list[DesignNode] = Field(default_factory=list, max_length=MAX_CHILDREN_PER_NODE)
    responsive: ResponsiveBehavior | None = None


class ContainerNode(StrictSpecModel):
    """Allowlisted width-constrained layout wrapper."""

    type: Literal["Container"] = "Container"
    max_width: Literal["sm", "md", "lg", "xl", "7xl"] = "xl"
    align: Literal["left", "center"] = "center"
    children: list[DesignNode] = Field(default_factory=list, max_length=MAX_CHILDREN_PER_NODE)
    responsive: ResponsiveBehavior | None = None


class StackNode(StrictSpecModel):
    """Allowlisted flex row/column stack."""

    type: Literal["Stack"] = "Stack"
    direction: Literal["row", "column"] = "column"
    gap: Literal["none", "xs", "sm", "md", "lg", "xl"] = "md"
    align: Literal["start", "center", "end", "stretch"] = "stretch"
    justify: Literal["start", "center", "end", "between"] = "start"
    wrap: bool = False
    children: list[DesignNode] = Field(default_factory=list, max_length=MAX_CHILDREN_PER_NODE)
    responsive: ResponsiveBehavior | None = None


class GridNode(StrictSpecModel):
    """Allowlisted responsive multi-column grid."""

    type: Literal["Grid"] = "Grid"
    columns: int = Field(default=2, ge=1, le=6)
    mobile_columns: int = Field(default=1, ge=1, le=2)
    tablet_columns: int = Field(default=2, ge=1, le=4)
    gap: Literal["xs", "sm", "md", "lg", "xl"] = "md"
    children: list[DesignNode] = Field(default_factory=list, max_length=MAX_CHILDREN_PER_NODE)
    responsive: ResponsiveBehavior | None = None


class CardNode(StrictSpecModel):
    """Allowlisted surface card."""

    type: Literal["Card"] = "Card"
    title: SafeText | None = Field(default=None, max_length=120)
    subtitle: SafeText | None = Field(default=None, max_length=200)
    variant: Literal["elevated", "outlined", "subtle"] = "elevated"
    padding: Literal["sm", "md", "lg"] = "md"
    children: list[DesignNode] = Field(default_factory=list, max_length=MAX_CHILDREN_PER_NODE)
    responsive: ResponsiveBehavior | None = None


DesignNode = Annotated[
    SectionNode
    | ContainerNode
    | StackNode
    | GridNode
    | NavbarNode
    | HeroNode
    | CardNode
    | TextNode
    | ButtonNode
    | ImageNode
    | InputNode
    | BadgeNode
    | DividerNode
    | FooterNode,
    Field(discriminator="type"),
]


class PageNode(StrictSpecModel):
    """Root page node wrapping all rendered page sections."""

    type: Literal["Page"] = "Page"
    max_width: Literal["full", "7xl", "6xl", "5xl"] = "7xl"
    padding: Literal["none", "sm", "md", "lg"] = "md"
    children: list[DesignNode] = Field(default_factory=list, max_length=MAX_CHILDREN_PER_NODE)


SectionNode.model_rebuild()
ContainerNode.model_rebuild()
StackNode.model_rebuild()
GridNode.model_rebuild()
CardNode.model_rebuild()


def _count_tree_metrics(node: Any, depth: int = 1) -> tuple[int, int]:
    """Return (max_depth, total_node_count) across a validated component tree."""
    max_depth = depth
    total = 1
    children = getattr(node, "children", None) or []
    for child in children:
        child_depth, child_count = _count_tree_metrics(child, depth + 1)
        max_depth = max(max_depth, child_depth)
        total += child_count
    return max_depth, total


class DesignSpec(StrictSpecModel):
    """Canonical versioned AI design specification consumed by the deterministic renderer."""

    schema_version: Literal["1.0"] = DESIGN_SPEC_SCHEMA_VERSION
    page: DesignPageMetadata
    viewport: DesignViewport = Field(default_factory=DesignViewport)
    tokens: DesignTokens = Field(default_factory=DesignTokens)
    root: PageNode

    @model_validator(mode="after")
    def validate_tree_bounds(self) -> DesignSpec:
        """Enforce bounded nesting depth and total node count."""
        max_depth, total_nodes = _count_tree_metrics(self.root, depth=1)
        if max_depth > MAX_SPEC_DEPTH:
            raise ValueError(
                f"Component tree depth {max_depth} exceeds maximum allowed depth {MAX_SPEC_DEPTH}."
            )
        if total_nodes > MAX_TOTAL_NODES:
            raise ValueError(
                f"Component node count {total_nodes} exceeds maximum {MAX_TOTAL_NODES}."
            )
        return self
