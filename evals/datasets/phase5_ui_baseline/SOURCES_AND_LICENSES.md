# Phase 5 UI Baseline Sample Dataset — Sources & Licenses

- **Dataset ID**: `phase5_ui_baseline` (`v1.0.0`)
- **Sample count**: 6 synthetic reference UI captures (5 desktop `1280×720`, 1 mobile `390×844`).
- **Source**: Authored directly inside `evals/datasets/phase5_ui_baseline/build_dataset.mjs` as standalone, offline HTML/CSS pages rendered deterministically using local headless Chromium (`@playwright/test`).
- **License**: **MIT / FrameForge AI project-owned**. Contains zero third-party screenshots, proprietary brand trademarks, copyrighted stock photography, or scraped web assets.
- **Ground truth provenance**: Text strings, reading order, bounding boxes (normalized `0..1`), and expected UI component roles (`Navbar`, `Hero`, `Card`, `Button`, `Input`, `Badge`, `Divider`, `Footer`) are extracted directly from Chromium `element.getBoundingClientRect()` at render time and stored in `manifest.jsonl`.
