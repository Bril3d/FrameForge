"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useTransition,
} from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Eye,
  EyeOff,
  FileWarning,
  ImageUp,
  Layers,
  Loader2,
  Play,
  RotateCcw,
  ScanText,
  ShieldCheck,
  Trash2,
  UploadCloud,
} from "lucide-react";

import type {
  AnalysisEnqueueResponse,
  AnalysisResponse,
  AssetResponse,
  BuildResponse,
  GenerationResponse,
  JobResponse,
  ProjectResponse,
  UploadIntentResponse,
} from "@frameforge/api-client";

import { updateProjectStatusAction } from "@/app/actions/projects";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { BuildPreviewPanel } from "@/components/workbench/build-preview-panel";
import {
  parseVisionObservations,
  VISION_PIPELINE_STAGES,
} from "@/lib/validation/analysis-schema";
import {
  DEMO_PIPELINE_STAGES,
  validateRasterImageFile,
  type ValidatedImageMeta,
} from "@/lib/validation/raster-image";

type WorkbenchTab = "preview" | "observations" | "sandbox-preview";
type UploadPhase =
  | "idle"
  | "issuing_intent"
  | "putting_object"
  | "verifying_asset";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function ProjectWorkbench({
  initialProject,
  initialAssets,
  initialJobs,
  initialAnalyses,
  initialGenerations = [],
  initialBuilds = [],
}: {
  initialProject: ProjectResponse;
  initialAssets: AssetResponse[];
  initialJobs: JobResponse[];
  initialAnalyses: AnalysisResponse[];
  initialGenerations?: GenerationResponse[];
  initialBuilds?: BuildResponse[];
}) {
  const [project, setProject] = useState<ProjectResponse>(initialProject);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [isUpdatingStatus, startStatusTransition] = useTransition();

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [localPreview, setLocalPreview] = useState<ValidatedImageMeta | null>(
    null,
  );
  const [persistedAsset, setPersistedAsset] = useState<AssetResponse | null>(
    () =>
      initialAssets.find((item) => item.processing_status === "ready") ??
      initialAssets[0] ??
      null,
  );

  const [validationError, setValidationError] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadPhase, setUploadPhase] = useState<UploadPhase>("idle");
  const [isDragging, setIsDragging] = useState(false);
  const [isValidatingFile, setIsValidatingFile] = useState(false);

  const [activeJobId, setActiveJobId] = useState<string | null>(
    initialJobs[0]?.id ?? null,
  );
  const [initialJobSnapshot, setInitialJobSnapshot] = useState<
    JobResponse | undefined
  >(initialJobs[0]);
  const [activeAnalysisId, setActiveAnalysisId] = useState<string | null>(
    initialAnalyses[0]?.id ?? null,
  );
  const [initialAnalysisSnapshot, setInitialAnalysisSnapshot] = useState<
    AnalysisResponse | undefined
  >(initialAnalyses[0]);

  const [jobTriggerError, setJobTriggerError] = useState<string | null>(null);
  const [isEnqueueing, setIsEnqueueing] = useState(false);

  const [activeTab, setActiveTab] = useState<WorkbenchTab>("preview");
  const [showOverlays, setShowOverlays] = useState(true);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const previewUrlRef = useRef<string | null>(null);

  useEffect(() => {
    return () => {
      if (previewUrlRef.current) {
        URL.revokeObjectURL(previewUrlRef.current);
        previewUrlRef.current = null;
      }
    };
  }, []);

  const clearSelectedFile = useCallback(() => {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current);
      previewUrlRef.current = null;
    }
    setSelectedFile(null);
    setLocalPreview(null);
    setValidationError(null);
    setUploadError(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  }, []);

  const handleFile = useCallback(async (file: File | undefined | null) => {
    if (!file) return;
    setIsValidatingFile(true);
    setValidationError(null);
    setUploadError(null);

    const result = await validateRasterImageFile(file);
    setIsValidatingFile(false);

    if (!result.ok) {
      setValidationError(result.message);
      return;
    }

    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current);
    }
    previewUrlRef.current = result.meta.previewUrl;
    setSelectedFile(file);
    setLocalPreview(result.meta);
    setActiveTab("preview");
  }, []);

  const jobQuery = useQuery<JobResponse>({
    queryKey: ["frameforge-job", activeJobId],
    enabled: activeJobId !== null,
    initialData:
      initialJobSnapshot && initialJobSnapshot.id === activeJobId
        ? initialJobSnapshot
        : undefined,
    queryFn: async () => {
      const response = await fetch(`/api/jobs/${activeJobId}`, {
        cache: "no-store",
      });
      const body = (await response.json()) as JobResponse & { detail?: string };
      if (!response.ok) {
        throw new Error(body.detail ?? "Unable to poll job status.");
      }
      return body;
    },
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === "completed" || status === "failed") {
        return false;
      }
      const attemptCount = query.state.dataUpdateCount ?? 0;
      return Math.min(2500, 800 + attemptCount * 200);
    },
  });

  const resolvedAnalysisId = useMemo(() => {
    const resultId = jobQuery.data?.result_json?.analysis_id;
    if (typeof resultId === "string" && resultId.length > 0) {
      return resultId;
    }
    return activeAnalysisId;
  }, [activeAnalysisId, jobQuery.data]);

  const analysisQuery = useQuery<AnalysisResponse>({
    queryKey: [
      "frameforge-analysis",
      resolvedAnalysisId,
      jobQuery.data?.status ?? null,
    ],
    enabled:
      resolvedAnalysisId !== null &&
      (jobQuery.data === undefined ||
        jobQuery.data.job_type !== "vision_analysis" ||
        jobQuery.data.status === "completed" ||
        jobQuery.data.status === "failed"),
    initialData:
      initialAnalysisSnapshot &&
      initialAnalysisSnapshot.id === resolvedAnalysisId &&
      initialAnalysisSnapshot.status === "completed"
        ? initialAnalysisSnapshot
        : undefined,
    queryFn: async () => {
      const response = await fetch(`/api/analyses/${resolvedAnalysisId}`, {
        cache: "no-store",
      });
      const body = (await response.json()) as AnalysisResponse & {
        detail?: string;
      };
      if (!response.ok) {
        throw new Error(body.detail ?? "Unable to load analysis output.");
      }
      return body;
    },
  });

  const parsedObservations = useMemo(
    () => parseVisionObservations(analysisQuery.data),
    [analysisQuery.data],
  );

  async function enqueueVisionAnalysis(assetId: string) {
    setJobTriggerError(null);
    setInitialJobSnapshot(undefined);
    setInitialAnalysisSnapshot(undefined);
    setActiveJobId(null);
    setActiveAnalysisId(null);
    setIsEnqueueing(true);

    try {
      const idempotencyKey = `vision-${project.id}-${assetId}-${Date.now()}`;
      const response = await fetch(`/api/projects/${project.id}/analyses`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify({ assetId }),
      });
      const body = (await response.json()) as AnalysisEnqueueResponse & {
        detail?: string;
      };
      if (!response.ok) {
        setJobTriggerError(
          body.detail ?? "Unable to enqueue vision analysis job.",
        );
        return;
      }
      setInitialAnalysisSnapshot(body.analysis);
      setActiveAnalysisId(body.analysis.id);
      setInitialJobSnapshot(body.job);
      setActiveJobId(body.job.id);
    } catch {
      setJobTriggerError("Network error while requesting vision analysis.");
    } finally {
      setIsEnqueueing(false);
    }
  }

  async function handleUploadAndAnalyze() {
    if (!selectedFile || !localPreview) return;
    setUploadError(null);
    setJobTriggerError(null);

    try {
      setUploadPhase("issuing_intent");
      const intentRes = await fetch(
        `/api/projects/${project.id}/upload-intents`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            filename: localPreview.fileName,
            contentType: localPreview.mimeType,
            byteSize: localPreview.byteSize,
          }),
        },
      );
      const intentBody = (await intentRes.json()) as UploadIntentResponse & {
        detail?: string;
      };
      if (!intentRes.ok) {
        setUploadError(intentBody.detail ?? "Failed to issue upload URL.");
        setUploadPhase("idle");
        return;
      }

      setUploadPhase("putting_object");
      const putRes = await fetch(intentBody.upload_url, {
        method: "PUT",
        headers: intentBody.required_headers,
        body: selectedFile,
      });
      if (!putRes.ok) {
        setUploadError(
          `Direct object-storage upload failed (HTTP ${putRes.status}).`,
        );
        setUploadPhase("idle");
        return;
      }

      setUploadPhase("verifying_asset");
      const completeRes = await fetch(
        `/api/assets/${intentBody.asset_id}/complete`,
        { method: "POST" },
      );
      const assetBody = (await completeRes.json()) as AssetResponse & {
        detail?: string;
      };
      if (!completeRes.ok) {
        setUploadError(
          assetBody.detail ?? "Server image decoding and normalization failed.",
        );
        setUploadPhase("idle");
        return;
      }

      setPersistedAsset(assetBody);
      clearSelectedFile();
      setUploadPhase("idle");
      await enqueueVisionAnalysis(assetBody.id);
    } catch {
      setUploadError(
        "Upload interrupted before completion. Check object storage availability and try again.",
      );
      setUploadPhase("idle");
    }
  }

  function handleStatusChange(nextStatus: string) {
    setStatusError(null);
    startStatusTransition(async () => {
      const result = await updateProjectStatusAction(project.id, nextStatus);
      if (!result.ok) {
        setStatusError(result.error);
        return;
      }
      setProject(result.data);
    });
  }

  function handleTabKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    const order: WorkbenchTab[] = ["preview", "observations", "sandbox-preview"];
    const idx = order.indexOf(activeTab);
    if (event.key === "ArrowRight") {
      event.preventDefault();
      setActiveTab(order[(idx + 1) % order.length]);
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      setActiveTab(order[(idx - 1 + order.length) % order.length]);
    }
  }

  const jobStatus = jobQuery.data;
  const stages =
    jobStatus?.job_type === "demo_asset_pipeline"
      ? DEMO_PIPELINE_STAGES
      : VISION_PIPELINE_STAGES;
  const activeStageIndex = jobStatus
    ? stages.findIndex((item) => item.key === jobStatus.stage)
    : -1;

  const previewSrc =
    localPreview?.previewUrl ?? persistedAsset?.preview_url ?? null;
  const previewAlt = localPreview
    ? `Staged local screenshot ${localPreview.fileName}`
    : persistedAsset
      ? `Normalized screenshot ${persistedAsset.original_filename ?? persistedAsset.id}`
      : "";
  const isUploading = uploadPhase !== "idle";
  const isJobRunning =
    jobStatus?.status === "queued" ||
    jobStatus?.status === "running" ||
    jobStatus?.status === "retrying";

  return (
    <main
      id="main-content"
      className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 sm:py-8"
    >
      {/* Top project header */}
      <div className="flex flex-col gap-4 border-b border-border pb-5 lg:flex-row lg:items-center lg:justify-between">
        <div className="min-w-0 space-y-1">
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="size-3.5" aria-hidden="true" />
            All projects
          </Link>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="truncate text-2xl font-semibold tracking-tight text-foreground">
              {project.name}
            </h1>
            <Badge
              variant={project.status === "active" ? "default" : "secondary"}
            >
              {project.status}
            </Badge>
          </div>
          {project.description ? (
            <p className="max-w-2xl text-sm text-muted-foreground">
              {project.description}
            </p>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <label
              htmlFor="project-status-select"
              className="text-xs font-medium text-muted-foreground"
            >
              Status
            </label>
            <select
              id="project-status-select"
              value={project.status}
              disabled={isUpdatingStatus}
              onChange={(event) => handleStatusChange(event.target.value)}
              className="h-8 rounded-md border border-input bg-card px-2.5 text-xs font-medium text-foreground focus-visible:outline-2 focus-visible:outline-signal"
            >
              <option value="draft">draft</option>
              <option value="active">active</option>
              <option value="archived">archived</option>
            </select>
          </div>
          <span className="rounded border border-border bg-card px-2.5 py-1 font-mono text-xs text-muted-foreground">
            {project.target_framework}
          </span>
        </div>
      </div>

      {statusError ? (
        <p
          role="alert"
          className="mt-4 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
        >
          {statusError}
        </p>
      ) : null}

      {/* Phase 5 vision baseline banner */}
      <aside
        aria-label="Phase 5 vision engine scope"
        className="mt-5 flex flex-wrap items-start justify-between gap-3 rounded-lg border border-verified/30 bg-card px-4 py-3 text-xs text-foreground"
      >
        <div className="space-y-0.5">
          <p className="flex items-center gap-1.5 font-semibold text-foreground">
            <ShieldCheck
              className="size-4 text-verified"
              aria-hidden="true"
            />
            Phase 5 Vision Engine Baseline Active
          </p>
          <p className="text-muted-foreground">
            Normalized screenshots are processed asynchronously in the ARQ
            worker via PaddleOCR + OpenCV geometry/layout heuristics. Raw
            observations (0..1 coordinates, text, reading order, provenance) are
            stored separately from heuristic UI role candidates; Gemini
            DesignSpec synthesis arrives in Phase 6.
          </p>
        </div>
        <Badge
          variant="outline"
          className="border-verified/40 bg-background text-verified"
        >
          PaddleOCR + OpenCV live
        </Badge>
      </aside>

      {/* Two-column workbench */}
      <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(320px,420px)_1fr] lg:items-start">
        {/* Left rail: upload & worker stages */}
        <div className="space-y-6">
          <section
            aria-label="Screenshot intake"
            className="rounded-lg border border-border bg-card p-5"
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-card-foreground">
                Screenshot intake
              </h2>
              <span className="font-mono text-[11px] text-muted-foreground">
                PNG · JPEG · WebP ≤ 10 MiB
              </span>
            </div>

            <div
              role="button"
              tabIndex={0}
              aria-label="Upload UI screenshot. Press Enter or Space to browse, drag and drop a file, or paste an image."
              onClick={() => fileInputRef.current?.click()}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  fileInputRef.current?.click();
                }
              }}
              onDragOver={(event) => {
                event.preventDefault();
                setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(event) => {
                event.preventDefault();
                setIsDragging(false);
                void handleFile(event.dataTransfer.files?.[0]);
              }}
              onPaste={(event) => {
                const pastedFile = event.clipboardData?.files?.[0];
                if (pastedFile) {
                  void handleFile(pastedFile);
                }
              }}
              className={`mt-3 flex cursor-pointer flex-col items-center justify-center rounded-md border-2 border-dashed px-4 py-7 text-center transition-colors ${
                isDragging
                  ? "border-signal bg-accent/60"
                  : "border-border bg-background/60 hover:border-signal/60 hover:bg-muted/40"
              }`}
            >
              <ImageUp
                className="size-7 text-muted-foreground"
                aria-hidden="true"
              />
              <p className="mt-2.5 text-sm font-medium text-foreground">
                {isValidatingFile
                  ? "Preflighting raster image..."
                  : "Drop screenshot or browse files"}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                Direct presigned MinIO upload, server EXIF strip, and worker
                OCR/layout extraction.
              </p>
              <input
                ref={fileInputRef}
                id="screenshot-file-input"
                type="file"
                accept="image/png,image/jpeg,image/webp"
                className="sr-only"
                onChange={(event) => void handleFile(event.target.files?.[0])}
              />
            </div>

            {validationError || uploadError ? (
              <div
                role="alert"
                className="mt-3 flex items-start gap-2 rounded-md border border-destructive/35 bg-destructive/10 px-3 py-2.5 text-xs text-destructive"
              >
                <FileWarning
                  className="mt-0.5 size-4 shrink-0"
                  aria-hidden="true"
                />
                <div>
                  <p className="font-medium">Upload rejected</p>
                  <p className="mt-0.5">{validationError ?? uploadError}</p>
                </div>
              </div>
            ) : null}

            {localPreview ? (
              <div className="mt-4 space-y-3 rounded-md border border-border bg-background p-3.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-xs font-medium text-foreground">
                      {localPreview.fileName}
                    </p>
                    <p className="mt-0.5 font-mono text-[11px] tabular-nums text-muted-foreground">
                      {localPreview.width}×{localPreview.height}px ·{" "}
                      {formatBytes(localPreview.byteSize)} ·{" "}
                      {localPreview.mimeType}
                    </p>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    disabled={isUploading}
                    aria-label="Clear selected screenshot"
                    onClick={clearSelectedFile}
                  >
                    <Trash2 className="size-3.5" aria-hidden="true" />
                  </Button>
                </div>

                <Button
                  type="button"
                  size="sm"
                  disabled={isUploading || isEnqueueing}
                  onClick={() => void handleUploadAndAnalyze()}
                  className="w-full gap-1.5"
                >
                  {isUploading ? (
                    <>
                      <Loader2
                        className="size-3.5 animate-spin"
                        aria-hidden="true"
                      />
                      {uploadPhase === "issuing_intent"
                        ? "Requesting presigned URL..."
                        : uploadPhase === "putting_object"
                          ? "Uploading to MinIO..."
                          : "Decoding & normalizing..."}
                    </>
                  ) : (
                    <>
                      <UploadCloud className="size-3.5" aria-hidden="true" />
                      Upload &amp; analyze screenshot
                    </>
                  )}
                </Button>
              </div>
            ) : null}

            {persistedAsset && !localPreview ? (
              <div className="mt-4 space-y-3 rounded-md border border-border bg-background p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-xs font-medium text-foreground">
                      {persistedAsset.original_filename ?? "Normalized asset"}
                    </p>
                    <p className="mt-0.5 font-mono text-[11px] tabular-nums text-muted-foreground">
                      {persistedAsset.width}×{persistedAsset.height}px ·{" "}
                      {formatBytes(
                        persistedAsset.normalized_byte_size ??
                          persistedAsset.byte_size,
                      )}{" "}
                      ·{" "}
                      {persistedAsset.normalized_mime_type ??
                        persistedAsset.mime_type}
                    </p>
                  </div>
                  <Badge variant="outline" className="text-[10px]">
                    {persistedAsset.processing_status}
                  </Badge>
                </div>

                <Button
                  type="button"
                  size="sm"
                  disabled={isEnqueueing || isJobRunning}
                  onClick={() => void enqueueVisionAnalysis(persistedAsset.id)}
                  className="w-full gap-1.5"
                >
                  {isEnqueueing || isJobRunning ? (
                    <>
                      <Loader2
                        className="size-3.5 animate-spin"
                        aria-hidden="true"
                      />
                      Running vision analysis...
                    </>
                  ) : (
                    <>
                      <Play className="size-3.5" aria-hidden="true" />
                      Run vision analysis
                    </>
                  )}
                </Button>
              </div>
            ) : null}
          </section>

          {/* Durable job progress */}
          <section
            aria-label="Vision pipeline progress"
            className="rounded-lg border border-border bg-card p-5"
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-card-foreground">
                Vision worker lifecycle
              </h2>
              {jobStatus ? (
                <Badge
                  variant={
                    jobStatus.status === "failed"
                      ? "destructive"
                      : jobStatus.status === "completed"
                        ? "default"
                        : "secondary"
                  }
                >
                  {jobStatus.status} · {jobStatus.progress}%
                </Badge>
              ) : (
                <span className="font-mono text-[11px] text-muted-foreground">
                  idle
                </span>
              )}
            </div>

            <div
              role="progressbar"
              aria-label="Vision analysis job progress"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={jobStatus?.progress ?? 0}
              className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-muted"
            >
              <div
                className={`h-full transition-all duration-200 ${
                  jobStatus?.status === "failed"
                    ? "bg-destructive"
                    : jobStatus?.status === "completed"
                      ? "bg-verified"
                      : "bg-signal"
                }`}
                style={{ width: `${jobStatus?.progress ?? 0}%` }}
              />
            </div>

            <ol className="mt-4 space-y-2.5" aria-live="polite">
              {stages.map((stage, index) => {
                const isCompleted =
                  jobStatus?.status === "completed" ||
                  (activeStageIndex > index && jobStatus?.status !== "failed");
                const isFailed =
                  jobStatus?.status === "failed" &&
                  (activeStageIndex === index ||
                    (activeStageIndex === -1 && index === 0));
                const isActive =
                  !isCompleted &&
                  !isFailed &&
                  jobStatus !== undefined &&
                  (activeStageIndex === index ||
                    (jobStatus.status === "retrying" &&
                      index === Math.max(0, activeStageIndex)));

                return (
                  <li
                    key={stage.key}
                    className="flex items-start gap-2.5 text-xs"
                  >
                    <span className="mt-0.5 shrink-0">
                      {isFailed ? (
                        <AlertCircle
                          className="size-4 text-destructive"
                          aria-hidden="true"
                        />
                      ) : isCompleted ? (
                        <CheckCircle2
                          className="size-4 text-verified"
                          aria-hidden="true"
                        />
                      ) : isActive ? (
                        <Loader2
                          className="size-4 animate-spin text-signal"
                          aria-hidden="true"
                        />
                      ) : (
                        <span className="inline-flex size-4 items-center justify-center rounded-full border border-border font-mono text-[10px] text-muted-foreground">
                          {index + 1}
                        </span>
                      )}
                    </span>
                    <div className="min-w-0">
                      <p
                        className={`font-medium ${
                          isFailed
                            ? "text-destructive"
                            : isCompleted || isActive
                              ? "text-foreground"
                              : "text-muted-foreground"
                        }`}
                      >
                        {stage.label}
                      </p>
                      <p className="text-[11px] text-muted-foreground">
                        {stage.description}
                      </p>
                    </div>
                  </li>
                );
              })}
            </ol>

            {jobTriggerError ? (
              <p
                role="alert"
                className="mt-4 rounded-md border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive"
              >
                {jobTriggerError}
              </p>
            ) : null}

            {jobStatus?.status === "failed" ? (
              <div
                role="alert"
                className="mt-4 space-y-2 rounded-md border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive"
              >
                <p className="font-semibold">{jobStatus.error_code}</p>
                <p>{jobStatus.error_detail}</p>
                {persistedAsset ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => void enqueueVisionAnalysis(persistedAsset.id)}
                    className="gap-1.5 bg-card text-foreground"
                  >
                    <RotateCcw className="size-3.5" aria-hidden="true" />
                    Retry analysis
                  </Button>
                ) : null}
              </div>
            ) : null}
          </section>
        </div>

        {/* Right workspace: preview overlay & structured observations */}
        <section
          aria-label="Inspection workspace"
          className="min-w-0 rounded-lg border border-border bg-card"
        >
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3 sm:px-5">
            <div
              role="tablist"
              aria-label="Workbench inspection views"
              onKeyDown={handleTabKeyDown}
              className="flex items-center gap-1"
            >
              <button
                type="button"
                role="tab"
                id="tab-preview"
                aria-selected={activeTab === "preview"}
                aria-controls="panel-preview"
                onClick={() => setActiveTab("preview")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  activeTab === "preview"
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                }`}
              >
                Screenshot preview
              </button>
              <button
                type="button"
                role="tab"
                id="tab-observations"
                aria-selected={activeTab === "observations"}
                aria-controls="panel-observations"
                onClick={() => setActiveTab("observations")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  activeTab === "observations"
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                }`}
              >
                Vision observations
              </button>
              <button
                type="button"
                role="tab"
                id="tab-sandbox-preview"
                aria-selected={activeTab === "sandbox-preview"}
                aria-controls="panel-sandbox-preview"
                onClick={() => setActiveTab("sandbox-preview")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  activeTab === "sandbox-preview"
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                }`}
              >
                Build &amp; ZIP export
              </button>
            </div>

            {parsedObservations && activeTab === "preview" ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setShowOverlays((prev) => !prev)}
                className="gap-1.5"
              >
                {showOverlays ? (
                  <>
                    <EyeOff className="size-3.5" aria-hidden="true" />
                    Hide boxes
                  </>
                ) : (
                  <>
                    <Eye className="size-3.5" aria-hidden="true" />
                    Show boxes
                  </>
                )}
              </Button>
            ) : null}
          </div>

          {activeTab === "preview" ? (
            <div
              role="tabpanel"
              id="panel-preview"
              aria-labelledby="tab-preview"
              className="p-4 sm:p-6"
            >
              {!previewSrc ? (
                <div className="flex min-h-[360px] flex-col items-center justify-center rounded-md border border-dashed border-border bg-background/60 px-6 py-12 text-center">
                  <Layers
                    className="size-8 text-muted-foreground"
                    aria-hidden="true"
                  />
                  <h3 className="mt-3 text-sm font-semibold text-foreground">
                    No screenshot loaded
                  </h3>
                  <p className="mt-1 max-w-sm text-xs text-muted-foreground">
                    Drop a PNG, JPEG, or WebP screenshot in the intake panel to
                    upload directly to MinIO, strip EXIF, and run PaddleOCR +
                    OpenCV region extraction.
                  </p>
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="relative mx-auto w-fit overflow-hidden rounded-md border border-border bg-background">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={previewSrc}
                      alt={previewAlt}
                      className="block max-h-[540px] w-auto max-w-full object-contain"
                    />
                    {parsedObservations && showOverlays ? (
                      <div
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-0"
                      >
                        {parsedObservations.regions.map((region) => (
                          <div
                            key={region.id}
                            style={{
                              left: `${region.bbox.x * 100}%`,
                              top: `${region.bbox.y * 100}%`,
                              width: `${region.bbox.w * 100}%`,
                              height: `${region.bbox.h * 100}%`,
                            }}
                            className="absolute border border-signal/80 bg-signal/5"
                          />
                        ))}
                        {parsedObservations.ocr.blocks.map((block) => (
                          <div
                            key={block.id}
                            style={{
                              left: `${block.bbox.x * 100}%`,
                              top: `${block.bbox.y * 100}%`,
                              width: `${block.bbox.w * 100}%`,
                              height: `${block.bbox.h * 100}%`,
                            }}
                            className="absolute border border-verified/80 bg-verified/10"
                          >
                            <span className="inline-block bg-verified px-1 font-mono text-[9px] font-semibold text-white">
                              {block.reading_order}
                            </span>
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </div>

                  {persistedAsset ? (
                    <div className="grid gap-2 rounded-md border border-border bg-background p-3 font-mono text-[11px] text-muted-foreground sm:grid-cols-2">
                      <p className="truncate">
                        Raw key: {persistedAsset.object_key}
                      </p>
                      <p className="truncate">
                        Normalized key: {persistedAsset.normalized_object_key}
                      </p>
                      <p className="truncate sm:col-span-2">
                        SHA-256: {persistedAsset.checksum_sha256}
                      </p>
                    </div>
                  ) : null}
                </div>
              )}
            </div>
          ) : activeTab === "observations" ? (
            <div
              role="tabpanel"
              id="panel-observations"
              aria-labelledby="tab-observations"
              className="p-4 sm:p-6"
            >
              {!parsedObservations ? (
                <div className="flex min-h-[360px] flex-col items-center justify-center rounded-md border border-dashed border-border bg-background/60 px-6 py-12 text-center">
                  <ScanText
                    className="size-8 text-muted-foreground"
                    aria-hidden="true"
                  />
                  <p className="mt-3 text-sm font-medium text-foreground">
                    No completed vision analysis yet
                  </p>
                  <p className="mt-1 max-w-md text-xs text-muted-foreground">
                    Upload a screenshot or run vision analysis on your normalized
                    asset to inspect OCR text spans, raw geometric regions, and
                    recorded model versions.
                  </p>
                </div>
              ) : (
                <div className="space-y-6">
                  {/* Metrics strip */}
                  <div className="grid gap-3 sm:grid-cols-4">
                    <div className="rounded-md border border-border bg-background p-3">
                      <p className="text-[11px] text-muted-foreground">
                        Processing time
                      </p>
                      <p className="mt-1 font-mono text-sm font-medium tabular-nums text-foreground">
                        {analysisQuery.data?.duration_ms ?? 0} ms
                      </p>
                    </div>
                    <div className="rounded-md border border-border bg-background p-3">
                      <p className="text-[11px] text-muted-foreground">
                        OCR blocks
                      </p>
                      <p className="mt-1 font-mono text-sm font-medium tabular-nums text-foreground">
                        {parsedObservations.ocr.block_count}
                      </p>
                    </div>
                    <div className="rounded-md border border-border bg-background p-3">
                      <p className="text-[11px] text-muted-foreground">
                        Geometric regions
                      </p>
                      <p className="mt-1 font-mono text-sm font-medium tabular-nums text-foreground">
                        {parsedObservations.regions.length}
                      </p>
                    </div>
                    <div className="rounded-md border border-border bg-background p-3">
                      <p className="text-[11px] text-muted-foreground">
                        Layout &amp; columns
                      </p>
                      <p className="mt-1 font-mono text-sm font-medium text-foreground">
                        {parsedObservations.layout.viewport_class} ·{" "}
                        {parsedObservations.layout.estimated_columns} col
                      </p>
                    </div>
                  </div>

                  {/* Raw OCR observations */}
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-xs font-semibold text-foreground">
                        OCR observations ({parsedObservations.ocr.provider})
                      </h3>
                      <span className="font-mono text-[11px] text-muted-foreground">
                        {parsedObservations.ocr.model_version}
                      </span>
                    </div>
                    {parsedObservations.ocr.blocks.length === 0 ? (
                      <p className="mt-2 rounded-md border border-border bg-background p-3 text-xs text-muted-foreground">
                        No readable text blocks detected in this image.
                      </p>
                    ) : (
                      <ul className="mt-2 divide-y divide-border rounded-md border border-border">
                        {parsedObservations.ocr.blocks.map((block) => (
                          <li
                            key={block.id}
                            className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs"
                          >
                            <div className="flex min-w-0 items-center gap-2.5">
                              <span className="inline-flex size-5 shrink-0 items-center justify-center rounded bg-muted font-mono text-[11px] font-medium text-foreground">
                                {block.reading_order}
                              </span>
                              <span className="truncate font-medium text-foreground">
                                {block.text}
                              </span>
                            </div>
                            <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                              ({block.bbox.x.toFixed(2)}, {block.bbox.y.toFixed(2)},{" "}
                              {block.bbox.w.toFixed(2)}, {block.bbox.h.toFixed(2)}) ·{" "}
                              {(block.confidence * 100).toFixed(0)}%
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  {/* Separated semantic heuristic candidates */}
                  <div>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-xs font-semibold text-foreground">
                        Semantic role candidates (heuristic, separate from raw observations)
                      </h3>
                      <Badge variant="outline" className="font-mono text-[10px]">
                        {
                          parsedObservations.layout.semantic_interpretations
                            .interpretation_method
                        }
                      </Badge>
                    </div>
                    <div className="mt-2 rounded-md border border-border">
                      <div className="hidden overflow-x-auto sm:block">
                        <table className="w-full text-left text-xs">
                          <thead className="border-b border-border bg-muted/60 text-muted-foreground">
                            <tr>
                              <th className="px-3 py-2 font-medium">Region</th>
                              <th className="px-3 py-2 font-medium">Role guess</th>
                              <th className="px-3 py-2 font-medium">Rationale</th>
                              <th className="px-3 py-2 text-right font-medium">
                                Confidence
                              </th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-border">
                            {parsedObservations.layout.semantic_interpretations.candidates
                              .slice(0, 12)
                              .map((cand) => (
                                <tr key={cand.region_id}>
                                  <td className="px-3 py-2 font-mono text-muted-foreground">
                                    {cand.region_id}
                                  </td>
                                  <td className="px-3 py-2 font-mono font-medium text-foreground">
                                    {cand.candidate_role}
                                  </td>
                                  <td className="px-3 py-2 text-muted-foreground">
                                    {cand.rationale}
                                  </td>
                                  <td className="px-3 py-2 text-right font-mono tabular-nums text-foreground">
                                    {(cand.confidence * 100).toFixed(0)}%
                                  </td>
                                </tr>
                              ))}
                          </tbody>
                        </table>
                      </div>
                      <ul className="divide-y divide-border sm:hidden">
                        {parsedObservations.layout.semantic_interpretations.candidates
                          .slice(0, 12)
                          .map((cand) => (
                            <li key={cand.region_id} className="space-y-1 p-3 text-xs">
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-mono font-medium text-foreground">
                                  {cand.candidate_role} ({cand.region_id})
                                </span>
                                <span className="font-mono tabular-nums text-foreground">
                                  {(cand.confidence * 100).toFixed(0)}%
                                </span>
                              </div>
                              <p className="text-muted-foreground">{cand.rationale}</p>
                            </li>
                          ))}
                      </ul>
                    </div>
                  </div>

                  {/* Runtime package versions */}
                  {parsedObservations.versions ? (
                    <div className="rounded-md border border-border bg-background p-3 font-mono text-[11px] text-muted-foreground">
                      <p className="font-semibold text-foreground">
                        Recorded runtime &amp; package versions
                      </p>
                      <p className="mt-1">
                        paddleocr {parsedObservations.versions.paddleocr} (
                        {parsedObservations.versions.ocr_model_version}) ·
                        paddlepaddle {parsedObservations.versions.paddlepaddle} ·
                        opencv {parsedObservations.versions.opencv} · pillow{" "}
                        {parsedObservations.versions.pillow} · detector{" "}
                        {parsedObservations.versions.detector_provider}:
                        {parsedObservations.versions.detector_version}
                      </p>
                    </div>
                  ) : null}
                </div>
              )}
            </div>
          ) : (
            <BuildPreviewPanel
              projectId={project.id}
              latestAnalysis={analysisQuery.data ?? initialAnalyses[0] ?? null}
              initialGenerations={initialGenerations}
              initialBuilds={initialBuilds}
              onJobStarted={(startedJob) => {
                setInitialJobSnapshot(startedJob);
                setActiveJobId(startedJob.id);
              }}
            />
          )}
        </section>
      </div>
    </main>
  );
}
