"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import type {
  ComparisonBenchmarkResult,
  EvaluationRunResponse,
} from "@frameforge/api-client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface EvaluationsDashboardProps {
  benchmarks: ComparisonBenchmarkResult[];
  evaluationRuns: EvaluationRunResponse[];
}

function formatDelta(value: number | undefined, decimals = 4, unit = ""): string {
  if (value === undefined || Number.isNaN(value)) {
    return "n/a";
  }
  const sign = value >= 0 ? "+" : "";
  return `${sign}${value.toFixed(decimals)}${unit}`;
}

export function EvaluationsDashboard({
  benchmarks,
  evaluationRuns,
}: EvaluationsDashboardProps) {
  const router = useRouter();
  const [selectedIndex, setSelectedIndex] = useState(0);
  const active = benchmarks[selectedIndex] ?? benchmarks[0] ?? null;

  const metricRows = active
    ? [
        {
          label: "OCR Character Error Rate (lower is better)",
          baseline: active.baseline.mean_cer.toFixed(4),
          enhanced: active.enhanced.mean_cer.toFixed(4),
          delta: formatDelta(active.deltas.cer_delta, 4),
        },
        {
          label: "OCR Word Error Rate (lower is better)",
          baseline: active.baseline.mean_wer.toFixed(4),
          enhanced: active.enhanced.mean_wer.toFixed(4),
          delta: formatDelta(active.deltas.wer_delta, 4),
        },
        {
          label: "UI Region Precision (@0.5 IoU)",
          baseline: active.baseline.region_precision.toFixed(4),
          enhanced: active.enhanced.region_precision.toFixed(4),
          delta: formatDelta(
            active.enhanced.region_precision - active.baseline.region_precision,
            4,
          ),
        },
        {
          label: "UI Region Recall (@0.5 IoU)",
          baseline: active.baseline.region_recall.toFixed(4),
          enhanced: active.enhanced.region_recall.toFixed(4),
          delta: formatDelta(
            active.enhanced.region_recall - active.baseline.region_recall,
            4,
          ),
        },
        {
          label: "UI Region F1 (@0.5 IoU)",
          baseline: active.baseline.region_f1.toFixed(4),
          enhanced: active.enhanced.region_f1.toFixed(4),
          delta: formatDelta(active.deltas.region_f1_delta, 4),
        },
        {
          label: "Mean Best Localization IoU",
          baseline: active.baseline.mean_best_iou.toFixed(4),
          enhanced: active.enhanced.mean_best_iou.toFixed(4),
          delta: formatDelta(active.deltas.mean_best_iou_delta, 4),
        },
        {
          label: "DesignSpec Schema-Valid Rate",
          baseline: `${(active.baseline.design_spec_valid_rate * 100).toFixed(1)}%`,
          enhanced: `${(active.enhanced.design_spec_valid_rate * 100).toFixed(1)}%`,
          delta: formatDelta(active.deltas.design_spec_valid_rate_delta, 4),
        },
        {
          label: "Template Render / Build Rate",
          baseline: `${(active.baseline.build_success_rate * 100).toFixed(1)}%`,
          enhanced: `${(active.enhanced.build_success_rate * 100).toFixed(1)}%`,
          delta: formatDelta(active.deltas.build_success_rate_delta, 4),
        },
        {
          label: `Visual Similarity (${active.enhanced.visual_similarity_metric})`,
          baseline: active.baseline.mean_ssim.toFixed(4),
          enhanced: active.enhanced.mean_ssim.toFixed(4),
          delta: formatDelta(active.deltas.ssim_delta, 4),
        },
        {
          label: "Static Accessibility Pass Rate",
          baseline: `${(active.baseline.a11y_pass_rate * 100).toFixed(1)}%`,
          enhanced: `${(active.enhanced.a11y_pass_rate * 100).toFixed(1)}%`,
          delta: formatDelta(active.deltas.a11y_pass_rate_delta, 4),
        },
        {
          label: "Mean End-to-End Latency",
          baseline: `${active.baseline.mean_latency_ms.toFixed(1)} ms`,
          enhanced: `${active.enhanced.mean_latency_ms.toFixed(1)} ms`,
          delta: formatDelta(active.deltas.latency_delta_ms, 1, " ms"),
        },
        {
          label: "P95 Latency",
          baseline: `${active.baseline.p95_latency_ms.toFixed(1)} ms`,
          enhanced: `${active.enhanced.p95_latency_ms.toFixed(1)} ms`,
          delta: formatDelta(
            active.enhanced.p95_latency_ms - active.baseline.p95_latency_ms,
            1,
            " ms",
          ),
        },
        {
          label: "Estimated Cost per Suite Run (USD)",
          baseline: `$${active.baseline.estimated_cost_usd.toFixed(6)}`,
          enhanced: `$${active.enhanced.estimated_cost_usd.toFixed(6)}`,
          delta: formatDelta(active.deltas.cost_delta_usd, 6),
        },
      ]
    : [];

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-5">
        <div>
          <p className="font-mono text-xs uppercase tracking-wider text-muted-foreground">
            Phase 9 · Experiment Tracking &amp; Benchmarks
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight text-foreground">
            Evaluation Run Comparisons
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Reproducible baseline vs enhanced pipeline telemetry tracked with MLflow and split-verified manifests.
          </p>
        </div>

        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => router.refresh()}
        >
          Refresh Telemetry
        </Button>
      </div>

      {active ? (
        <section
          aria-labelledby="benchmark-comparison-heading"
          className="space-y-4 rounded-lg border border-border bg-card p-5"
        >
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <h2
                id="benchmark-comparison-heading"
                className="text-base font-semibold text-foreground"
              >
                {active.dataset_name} · v{active.dataset_version}
              </h2>
              <p className="mt-1 font-mono text-xs text-muted-foreground">
                Generated {new Date(active.generated_at).toUTCString()} · Python{" "}
                {active.environment.python_version ?? "unknown"}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="outline">Split: {active.split}</Badge>
              <Badge variant="outline">Samples: N={active.enhanced.sample_count}</Badge>
              <Badge
                variant={active.leakage_check_passed ? "default" : "destructive"}
              >
                Leakage check: {active.leakage_check_passed ? "PASS" : "FAIL"}
              </Badge>
            </div>
          </div>

          {benchmarks.length > 1 ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-medium text-muted-foreground">
                Snapshot:
              </span>
              {benchmarks.map((item, idx) => (
                <button
                  key={`${item.dataset_name}-${item.generated_at}`}
                  type="button"
                  onClick={() => setSelectedIndex(idx)}
                  className={`rounded-md border px-2.5 py-1 font-mono text-xs transition-colors ${
                    idx === selectedIndex
                      ? "border-primary bg-primary/10 text-foreground"
                      : "border-border bg-background text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {item.dataset_name} ({item.split})
                </button>
              ))}
            </div>
          ) : null}

          <div className="grid gap-3 rounded-md border border-border bg-muted/30 p-3 text-xs sm:grid-cols-2">
            <div>
              <p className="font-medium text-foreground">
                Baseline: {active.baseline.pipeline_name}
              </p>
              <p className="mt-0.5 font-mono text-muted-foreground">
                OCR={active.baseline.ocr_provider} · Detector=
                {active.baseline.detector_name} · MLflow=
                {active.baseline.mlflow_run_id ?? "unlogged"}
              </p>
            </div>
            <div>
              <p className="font-medium text-foreground">
                Enhanced: {active.enhanced.pipeline_name}
              </p>
              <p className="mt-0.5 font-mono text-muted-foreground">
                OCR={active.enhanced.ocr_provider} · LLM=
                {active.enhanced.llm_provider} · MLflow=
                {active.enhanced.mlflow_run_id ?? "unlogged"}
              </p>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
                  <th className="py-2.5 pr-4 font-medium">Metric</th>
                  <th className="px-3 py-2.5 text-right font-medium">Baseline</th>
                  <th className="px-3 py-2.5 text-right font-medium">Enhanced</th>
                  <th className="py-2.5 pl-3 text-right font-medium">Delta</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70">
                {metricRows.map((row) => (
                  <tr key={row.label}>
                    <td className="py-2.5 pr-4 text-foreground">{row.label}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-xs text-muted-foreground">
                      {row.baseline}
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono text-xs font-medium text-foreground">
                      {row.enhanced}
                    </td>
                    <td className="py-2.5 pl-3 text-right font-mono text-xs text-foreground">
                      {row.delta}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="rounded-md border border-border/80 bg-background p-3 text-xs text-muted-foreground">
            <p className="font-medium text-foreground">
              Measurement Scope &amp; Known Limitations
            </p>
            <ul className="mt-1.5 list-disc space-y-1 pl-4">
              <li>
                Dataset <code className="font-mono">{active.dataset_name}</code>{" "}
                contains synthetic MIT fixtures and tracks relative regression behavior,
                not arbitrary production screenshot accuracy.
              </li>
              <li>
                Visual similarity uses{" "}
                <code className="font-mono">
                  {active.enhanced.visual_similarity_metric}
                </code>{" "}
                against{" "}
                <code className="font-mono">
                  {active.enhanced.visual_similarity_source}
                </code>
                .
              </li>
              <li>
                Region detection evaluates OpenCV contour + OCR clustering heuristics
                rather than a fine-tuned UI YOLO detector.
              </li>
            </ul>
          </div>
        </section>
      ) : (
        <section className="rounded-lg border border-dashed border-border bg-card p-8 text-center">
          <h2 className="text-sm font-medium text-foreground">
            No benchmark reports recorded yet
          </h2>
          <p className="mt-1 text-xs text-muted-foreground">
            Run{" "}
            <code className="font-mono">
              uv run --project services/backend python evals/run_phase9_eval.py
            </code>{" "}
            to generate MLflow-backed comparison metrics.
          </p>
        </section>
      )}

      <section
        aria-labelledby="project-eval-runs-heading"
        className="space-y-3 rounded-lg border border-border bg-card p-5"
      >
        <div className="flex items-center justify-between">
          <h2
            id="project-eval-runs-heading"
            className="text-base font-semibold text-foreground"
          >
            Project Evaluation Runs ({evaluationRuns.length})
          </h2>
        </div>

        {evaluationRuns.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No persisted generation evaluation runs recorded for your projects yet.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
                  <th className="py-2 pr-3 font-medium">Run ID</th>
                  <th className="px-3 py-2 font-medium">Evaluator</th>
                  <th className="px-3 py-2 font-medium">Dataset</th>
                  <th className="px-3 py-2 font-medium">Metrics</th>
                  <th className="py-2 pl-3 font-medium">Created</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70">
                {evaluationRuns.map((run) => (
                  <tr key={run.id}>
                    <td className="py-2 pr-3 font-mono text-xs text-foreground">
                      {run.id.slice(0, 8)}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-muted-foreground">
                      {run.evaluator_version}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-muted-foreground">
                      {run.dataset_version ?? "runtime"}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-foreground">
                      {JSON.stringify(run.metrics ?? {})}
                    </td>
                    <td className="py-2 pl-3 text-xs text-muted-foreground">
                      {new Date(run.created_at).toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
