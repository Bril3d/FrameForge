from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import mlflow


class MLflowExperimentTracker:
    """Thin adapter around MLflow experiment runs, parameters, metrics, and artifacts."""

    def __init__(
        self,
        *,
        tracking_uri: str | None = None,
        experiment_name: str = "frameforge-phase9-evals",
    ) -> None:
        os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
        resolved_uri = tracking_uri or os.environ.get("MLFLOW_TRACKING_URI")
        if not resolved_uri:
            default_dir = (Path.cwd() / ".tmp" / "mlflow").resolve()
            default_dir.mkdir(parents=True, exist_ok=True)
            db_path = (default_dir / "mlflow.db").as_posix()
            resolved_uri = f"sqlite:///{db_path}"
        if resolved_uri.startswith("file:"):
            os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
        self.tracking_uri = resolved_uri
        self.experiment_name = experiment_name

    def log_run(
        self,
        *,
        run_name: str,
        params: dict[str, Any],
        metrics: dict[str, float],
        tags: dict[str, str] | None = None,
        artifacts: dict[str, str | bytes] | None = None,
    ) -> str:
        """Record a benchmark run in MLflow and return the created run_id."""
        if self.tracking_uri.startswith("file:"):
            os.environ["MLFLOW_ALLOW_FILE_STORE"] = "true"
        mlflow.set_tracking_uri(self.tracking_uri)
        mlflow.set_experiment(self.experiment_name)

        clean_params = {k: str(v)[:250] for k, v in params.items()}
        clean_metrics = {k: float(v) for k, v in metrics.items()}

        with mlflow.start_run(run_name=run_name) as run:
            mlflow.log_params(clean_params)
            mlflow.log_metrics(clean_metrics)
            if tags:
                mlflow.set_tags({k: str(v) for k, v in tags.items()})
            if artifacts:
                with tempfile.TemporaryDirectory(prefix="ff-mlflow-") as tmp_dir:
                    tmp_root = Path(tmp_dir)
                    for rel_name, payload in artifacts.items():
                        target = tmp_root / Path(rel_name).name
                        if isinstance(payload, bytes):
                            target.write_bytes(payload)
                        else:
                            target.write_text(payload, encoding="utf-8")
                    mlflow.log_artifacts(str(tmp_root), artifact_path="evaluation")
            return str(run.info.run_id)
