import json
from copy import deepcopy
from typing import Any

import pytest
from pydantic import ValidationError

from app.domain.design_spec import DESIGN_SPEC_SCHEMA_VERSION, DesignSpec


def make_valid_spec_dict() -> dict[str, Any]:
    """Return a rich, schema-valid DesignSpec fixture covering all allowlisted components."""
    return {
        "schema_version": DESIGN_SPEC_SCHEMA_VERSION,
        "page": {
            "title": "Acme Analytics Landing",
            "description": "Modern SaaS analytics dashboard landing page.",
            "language": "en",
            "theme_mode": "light",
        },
        "viewport": {
            "width": 1440,
            "height": 900,
            "breakpoint": "desktop",
        },
        "tokens": {
            "surface": "slate",
            "accent": "indigo",
            "radius": "md",
            "font_family": "sans",
            "density": "comfortable",
        },
        "root": {
            "type": "Page",
            "max_width": "7xl",
            "padding": "md",
            "children": [
                {
                    "type": "Navbar",
                    "brand_name": "AcmePulse",
                    "brand_href": "/",
                    "links": [
                        {"label": "Features", "href": "#features"},
                        {"label": "Docs", "href": "https://docs.example.com/pulse"},
                    ],
                    "cta_label": "Get Started",
                    "cta_href": "#signup",
                    "sticky": True,
                },
                {
                    "type": "Section",
                    "id": "hero",
                    "background": "surface",
                    "spacing": "lg",
                    "children": [
                        {
                            "type": "Container",
                            "max_width": "xl",
                            "align": "center",
                            "children": [
                                {
                                    "type": "Hero",
                                    "eyebrow": "v2.4 Release",
                                    "heading": "Operational telemetry without guesswork.",
                                    "subheading": (
                                        "Inspect pipelines, latency, and audits in one workspace."
                                    ),
                                    "align": "left",
                                    "primary_cta_label": "Launch Console",
                                    "primary_cta_href": "/dashboard",
                                    "secondary_cta_label": "Read Architecture",
                                    "secondary_cta_href": "https://example.com/arch",
                                    "image_asset_ref": "placeholder:analytics-hero",
                                    "image_alt": "Telemetry chart overview",
                                }
                            ],
                        }
                    ],
                },
                {
                    "type": "Section",
                    "id": "features",
                    "background": "subtle",
                    "spacing": "md",
                    "children": [
                        {
                            "type": "Grid",
                            "columns": 2,
                            "mobile_columns": 1,
                            "tablet_columns": 2,
                            "gap": "md",
                            "children": [
                                {
                                    "type": "Card",
                                    "title": "Real-time Traces",
                                    "subtitle": "Sub-second spans",
                                    "variant": "elevated",
                                    "padding": "md",
                                    "children": [
                                        {
                                            "type": "Stack",
                                            "direction": "column",
                                            "gap": "sm",
                                            "align": "start",
                                            "justify": "start",
                                            "wrap": False,
                                            "children": [
                                                {
                                                    "type": "Badge",
                                                    "label": "Live",
                                                    "tone": "success",
                                                },
                                                {
                                                    "type": "Text",
                                                    "content": (
                                                        "Track every API and worker stage reliably."
                                                    ),
                                                    "variant": "body",
                                                    "tone": "default",
                                                    "align": "left",
                                                },
                                                {
                                                    "type": "Divider",
                                                    "orientation": "horizontal",
                                                    "spacing": "sm",
                                                },
                                                {
                                                    "type": "Image",
                                                    "asset_ref": "placeholder:trace-preview",
                                                    "alt": "Trace waterfall preview",
                                                    "aspect_ratio": "video",
                                                    "rounded": "md",
                                                },
                                                {
                                                    "type": "Input",
                                                    "label": "Work Email",
                                                    "name": "work_email",
                                                    "input_type": "email",
                                                    "placeholder": "you@company.com",
                                                    "required": True,
                                                },
                                                {
                                                    "type": "Button",
                                                    "label": "Request Access",
                                                    "variant": "primary",
                                                    "size": "md",
                                                    "href": "#signup",
                                                    "disabled": False,
                                                },
                                            ],
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                },
                {
                    "type": "Footer",
                    "copyright_text": "2026 AcmePulse Inc.",
                    "links": [{"label": "Privacy", "href": "/privacy"}],
                },
            ],
        },
    }


def test_design_spec_accepts_valid_fixture() -> None:
    payload = make_valid_spec_dict()
    spec = DesignSpec.model_validate(payload)
    assert spec.schema_version == DESIGN_SPEC_SCHEMA_VERSION
    assert spec.root.type == "Page"
    assert len(spec.root.children) == 4


def test_design_spec_rejects_unknown_fields_and_disallowed_components() -> None:
    payload = make_valid_spec_dict()
    payload["unexpected"] = "nope"
    with pytest.raises(ValidationError):
        DesignSpec.model_validate(payload)

    disallowed = make_valid_spec_dict()
    disallowed["root"]["children"].append({"type": "CustomScriptWidget", "code": "alert(1)"})
    with pytest.raises(ValidationError):
        DesignSpec.model_validate(disallowed)

    inline_handler = make_valid_spec_dict()
    inline_handler["root"]["children"][0]["onClick"] = "alert(1)"
    with pytest.raises(ValidationError):
        DesignSpec.model_validate(inline_handler)


@pytest.mark.parametrize(
    "bad_href",
    [
        "javascript:alert(1)",
        "JAVASCRIPT:alert(1)",
        "j a v a s c r i p t:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "file:///etc/passwd",
        "http://insecure.example.com/phish",
        "https://example.com/\nnewline",
    ],
)
def test_design_spec_rejects_unsafe_links(bad_href: str) -> None:
    payload = make_valid_spec_dict()
    payload["root"]["children"][0]["cta_href"] = bad_href
    with pytest.raises(ValidationError):
        DesignSpec.model_validate(payload)


@pytest.mark.parametrize(
    "bad_asset_ref",
    [
        "javascript:alert(1)",
        "data:image/svg+xml,<svg onload=alert(1)/>",
        "https://evil.example.com/tracker.png",
        "../secret.png",
        "/etc/passwd",
    ],
)
def test_design_spec_rejects_unsafe_image_asset_refs(bad_asset_ref: str) -> None:
    payload = make_valid_spec_dict()
    hero = payload["root"]["children"][1]["children"][0]["children"][0]
    hero["image_asset_ref"] = bad_asset_ref
    with pytest.raises(ValidationError):
        DesignSpec.model_validate(payload)


def test_design_spec_rejects_excessive_nesting_depth() -> None:
    payload = make_valid_spec_dict()
    deep_node: dict[str, Any] = {
        "type": "Text",
        "content": "Too deep",
        "variant": "body",
        "tone": "default",
        "align": "left",
    }
    for _ in range(9):
        deep_node = {
            "type": "Container",
            "max_width": "lg",
            "align": "left",
            "children": [deep_node],
        }
    payload["root"]["children"] = [deep_node]
    with pytest.raises(ValidationError):
        DesignSpec.model_validate(payload)


def test_design_spec_rejects_excessive_arrays_and_strings() -> None:
    payload = make_valid_spec_dict()
    payload["page"]["title"] = "X" * 200
    with pytest.raises(ValidationError):
        DesignSpec.model_validate(payload)

    many_links = make_valid_spec_dict()
    many_links["root"]["children"][0]["links"] = [
        {"label": f"Link {i}", "href": f"#link-{i}"} for i in range(15)
    ]
    with pytest.raises(ValidationError):
        DesignSpec.model_validate(many_links)


@pytest.mark.parametrize(
    "malicious_text",
    [
        "<script>alert('xss')</script>",
        "Hello <img src=x onerror=alert(1)>",
        "Click me dangerouslySetInnerHTML={{__html: 'x'}}",
        "eval(process.env.GEMINI_API_KEY)",
        "new Function('return 1')()",
    ],
)
def test_design_spec_rejects_active_html_or_code_injection_in_text(malicious_text: str) -> None:
    payload = deepcopy(make_valid_spec_dict())
    payload["page"]["title"] = malicious_text
    with pytest.raises(ValidationError):
        DesignSpec.model_validate(payload)

    json_payload = deepcopy(make_valid_spec_dict())
    json_payload["root"]["children"][0]["brand_name"] = malicious_text
    with pytest.raises(ValidationError):
        DesignSpec.model_validate_json(json.dumps(json_payload))
