# FrameForge Benchmark Datasets & DVC Pattern

## Layout

- `phase5_ui_baseline/`: Phase 5 Vision Engine synthetic OCR/geometry baseline (6 images).
- `phase9_ui_eval/`: Phase 9 end-to-end versioned dataset manifest (`9` project-owned synthetic MIT images split `3 train / 3 validation / 3 test`, zero cross-split hash leakage).

## Versioning Datasets with DVC + Cloudflare R2

`.dvc/config` configures an S3-compatible remote (`r2_evals`) matching Cloudflare R2 without storing credentials in Git:

```ini
[core]
    remote = r2_evals
['remote "r2_evals"']
    url = s3://frameforge-evals-datasets/dvc
    endpointurl = https://<ACCOUNT_ID>.r2.cloudflarestorage.com
    region = auto
```

To push or pull large private evaluation corpora without committing large binary files or secrets:

1. Configure local credentials in git-ignored `.dvc/config.local` (or `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` env vars):
   ```powershell
   uv run --project services/backend dvc remote modify --local r2_evals access_key_id <R2_ACCESS_KEY>
   uv run --project services/backend dvc remote modify --local r2_evals secret_access_key <R2_SECRET_KEY>
   ```
2. Track large external datasets with `dvc add evals/datasets/<dataset_dir>` and `dvc push`.
3. Never commit `.env`, `.dvc/config.local`, proprietary client screenshots, or unlicensed datasets.
