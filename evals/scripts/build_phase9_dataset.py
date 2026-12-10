from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/segoeui.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return ImageFont.truetype(str(candidate), size=size)
    return ImageFont.load_default(size=size)


_SPECS = [
    {
        "id": "ui-train-01",
        "split": "train",
        "size": (1280, 800),
        "brand": "Northstar Cloud",
        "headline": "Deploy Edge Workers",
        "subhead": "Zero cold starts across thirty regions",
        "cta": "Start Free Trial",
        "cards": ["Compute", "Storage", "Telemetry"],
        "accent": (15, 118, 110),
    },
    {
        "id": "ui-train-02",
        "split": "train",
        "size": (1280, 800),
        "brand": "VectorLedger",
        "headline": "Audit Treasury Flows",
        "subhead": "Real time reconciliation for finance teams",
        "cta": "Request Demo",
        "cards": ["Ledgers", "Approvals", "Exports"],
        "accent": (30, 64, 175),
    },
    {
        "id": "ui-train-03",
        "split": "train",
        "size": (440, 820),
        "brand": "PulseCheck",
        "headline": "Mobile Health Summary",
        "subhead": "Daily vitals and recovery signals",
        "cta": "View Trends",
        "cards": ["Heart Rate", "Sleep Score"],
        "accent": (180, 83, 9),
    },
    {
        "id": "ui-val-01",
        "split": "validation",
        "size": (1280, 800),
        "brand": "RelayOps",
        "headline": "Incident Timeline Hub",
        "subhead": "Coordinate postmortems and service SLAs",
        "cta": "Create Incident",
        "cards": ["Alerts", "Runbooks", "Metrics"],
        "accent": (126, 34, 206),
    },
    {
        "id": "ui-val-02",
        "split": "validation",
        "size": (1280, 800),
        "brand": "CedarDocs",
        "headline": "Team Knowledge Base",
        "subhead": "Versioned architecture notes and ADRs",
        "cta": "New Document",
        "cards": ["Search", "Reviews", "Templates"],
        "accent": (21, 128, 61),
    },
    {
        "id": "ui-val-03",
        "split": "validation",
        "size": (440, 820),
        "brand": "FreightTrack",
        "headline": "Route Dispatch Status",
        "subhead": "Live carrier ETA updates",
        "cta": "Track Shipment",
        "cards": ["Active Loads", "Customs"],
        "accent": (190, 24, 93),
    },
    {
        "id": "ui-test-01",
        "split": "test",
        "size": (1280, 800),
        "brand": "FrameForge Eval",
        "headline": "Build Accessible Interfaces",
        "subhead": "Deterministic React components from screenshots",
        "cta": "Launch Builder",
        "cards": ["Vision", "DesignSpec", "Preview"],
        "accent": (15, 118, 110),
    },
    {
        "id": "ui-test-02",
        "split": "test",
        "size": (1280, 800),
        "brand": "Kestrel Analytics",
        "headline": "Measure Release Quality",
        "subhead": "Automated regression checks for every PR",
        "cta": "Inspect Runs",
        "cards": ["Latency", "Coverage", "Cost"],
        "accent": (37, 99, 235),
    },
    {
        "id": "ui-test-03",
        "split": "test",
        "size": (440, 820),
        "brand": "VaultPay",
        "headline": "Checkout Confirmation",
        "subhead": "Review itemized order totals",
        "cta": "Complete Order",
        "cards": ["Subtotal", "Shipping"],
        "accent": (180, 83, 9),
    },
]


def _norm_box(x1: int, y1: int, x2: int, y2: int, w: int, h: int) -> dict[str, float]:
    return {
        "x": round(x1 / w, 4),
        "y": round(y1 / h, 4),
        "w": round((x2 - x1) / w, 4),
        "h": round((y2 - y1) / h, 4),
    }


def main() -> None:
    dataset_root = Path(__file__).resolve().parents[1] / "datasets" / "phase9_ui_eval"
    images_dir = dataset_root / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    f_brand = _load_font(22)
    f_h1 = _load_font(38)
    f_body = _load_font(22)
    f_btn = _load_font(20)
    f_card = _load_font(24)

    samples = []
    for item in _SPECS:
        w, h = item["size"]  # type: ignore[misc]
        accent = item["accent"]  # type: ignore[assignment]
        img = Image.new("RGB", (w, h), color=(248, 250, 252))
        draw = ImageDraw.Draw(img)

        gt_texts = []
        gt_regions = []
        order = 1

        pad = 24
        # Navbar
        nav_box = (pad, 20, w - pad, 96)
        draw.rectangle(nav_box, fill=(255, 255, 255), outline=(203, 213, 225), width=2)
        draw.text((pad + 20, 44), item["brand"], fill=(15, 23, 42), font=f_brand)  # type: ignore[arg-type]
        gt_texts.append(
            {
                "order": order,
                "text": item["brand"],
                "bbox": _norm_box(pad + 20, 40, min(w - pad, pad + 260), 76, w, h),
            }
        )
        order += 1
        gt_regions.append(
            {"id": "reg-navbar", "role": "Navbar", "bbox": _norm_box(*nav_box, w, h)}
        )

        # Hero
        hero_box = (pad, 120, w - pad, 340)
        draw.rectangle(hero_box, fill=(255, 255, 255), outline=(148, 163, 184), width=2)
        draw.text((pad + 28, 148), item["headline"], fill=(15, 23, 42), font=f_h1)  # type: ignore[arg-type]
        gt_texts.append(
            {
                "order": order,
                "text": item["headline"],
                "bbox": _norm_box(pad + 28, 144, w - pad - 28, 200, w, h),
            }
        )
        order += 1

        draw.text((pad + 28, 212), item["subhead"], fill=(71, 85, 105), font=f_body)  # type: ignore[arg-type]
        gt_texts.append(
            {
                "order": order,
                "text": item["subhead"],
                "bbox": _norm_box(pad + 28, 208, w - pad - 28, 248, w, h),
            }
        )
        order += 1

        cta_box = (pad + 28, 268, min(w - pad - 28, pad + 268), 316)
        draw.rectangle(cta_box, fill=accent)  # type: ignore[arg-type]
        draw.text((pad + 46, 281), item["cta"], fill=(255, 255, 255), font=f_btn)  # type: ignore[arg-type]
        gt_texts.append(
            {"order": order, "text": item["cta"], "bbox": _norm_box(*cta_box, w, h)}
        )
        order += 1
        gt_regions.append(
            {"id": "reg-hero", "role": "Hero", "bbox": _norm_box(*hero_box, w, h)}
        )

        # Feature cards
        cards: list[str] = item["cards"]  # type: ignore[assignment]
        top_y = 372
        if w >= 800:
            cols = len(cards)
            gap = 20
            col_w = (w - 2 * pad - gap * (cols - 1)) // cols
            for idx, card_title in enumerate(cards):
                x1 = pad + idx * (col_w + gap)
                box = (x1, top_y, x1 + col_w, top_y + 240)
                draw.rectangle(
                    box, fill=(255, 255, 255), outline=(203, 213, 225), width=2
                )
                draw.text(
                    (x1 + 20, top_y + 28), card_title, fill=(15, 23, 42), font=f_card
                )
                gt_texts.append(
                    {
                        "order": order,
                        "text": card_title,
                        "bbox": _norm_box(
                            x1 + 20, top_y + 24, x1 + col_w - 20, top_y + 64, w, h
                        ),
                    }
                )
                order += 1
                gt_regions.append(
                    {
                        "id": f"reg-card-{idx + 1}",
                        "role": "Card",
                        "bbox": _norm_box(*box, w, h),
                    }
                )
        else:
            card_h = 150
            for idx, card_title in enumerate(cards):
                cy1 = top_y + idx * (card_h + 18)
                box = (pad, cy1, w - pad, cy1 + card_h)
                draw.rectangle(
                    box, fill=(255, 255, 255), outline=(203, 213, 225), width=2
                )
                draw.text(
                    (pad + 20, cy1 + 24), card_title, fill=(15, 23, 42), font=f_card
                )
                gt_texts.append(
                    {
                        "order": order,
                        "text": card_title,
                        "bbox": _norm_box(
                            pad + 20, cy1 + 20, w - pad - 20, cy1 + 60, w, h
                        ),
                    }
                )
                order += 1
                gt_regions.append(
                    {
                        "id": f"reg-card-{idx + 1}",
                        "role": "Card",
                        "bbox": _norm_box(*box, w, h),
                    }
                )

        img_rel = f"images/{item['id']}.png"
        out_path = dataset_root / img_rel
        img.save(out_path, format="PNG")
        digest = hashlib.sha256(out_path.read_bytes()).hexdigest()

        samples.append(
            {
                "id": item["id"],
                "split": item["split"],
                "image_path": img_rel,
                "sha256": digest,
                "width": w,
                "height": h,
                "license": "MIT",
                "source": "FrameForge synthetic Phase 9 UI fixture generator (MIT)",
                "ground_truth_texts": gt_texts,
                "ground_truth_regions": gt_regions,
                "expected_components": [
                    "Page",
                    "Navbar",
                    "Hero",
                    "Grid",
                    "Card",
                    "Footer",
                ],
            }
        )

    manifest = {
        "dataset_name": "phase9_ui_eval",
        "dataset_version": "1.0.0",
        "license": "MIT",
        "source": (
            "FrameForge AI project-owned synthetic UI fixtures "
            "(evals/scripts/build_phase9_dataset.py)"
        ),
        "samples": samples,
    }
    (dataset_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Generated {len(samples)} Phase 9 dataset samples in {dataset_root}")


if __name__ == "__main__":
    main()
