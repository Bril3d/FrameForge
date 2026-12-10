# Sources & Licenses — `phase9_ui_eval`

- **Dataset Name**: `phase9_ui_eval`
- **Version**: `1.0.0`
- **License**: `MIT` (100% project-owned synthetic renders generated deterministically by `evals/scripts/build_phase9_dataset.py`)
- **Splits**:
  - `train`: 3 samples (`ui-train-01`, `ui-train-02`, `ui-train-03`)
  - `validation`: 3 samples (`ui-val-01`, `ui-val-02`, `ui-val-03`)
  - `test`: 3 samples (`ui-test-01`, `ui-test-02`, `ui-test-03`)
- **Leakage Controls**: Enforced by `load_and_validate_dataset()` — distinct sample IDs and zero shared SHA-256 image digests across `train`, `validation`, and `test`.
- **Attribution / Scope Note**: These synthetic UI fixtures benchmark deterministic regression and relative pipeline deltas (Contour-Only Baseline vs Enhanced CV+OCR+DesignSpec). They do not measure in-the-wild accuracy across external production web screenshots.
