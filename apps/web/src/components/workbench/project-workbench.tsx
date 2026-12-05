"use client";

import {
  useCallback,
  useEffect,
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
  FileWarning,
  ImageUp,
  Layers,
  Loader2,
  Play,
  RotateCcw,
  ShieldCheck,
  Trash2,
  UploadCloud,
} from "lucide-react";

import type {
  AssetResponse,
  JobResponse,
  ProjectResponse,
  UploadIntentResponse,
} from "@frameforge/api-client";

import { updateProjectStatusAction } from "@/app/actions/projects";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DEMO_PIPELINE_STAGES,
  validateRasterImageFile,
  type ValidatedImageMeta,
} from "@/lib/validation/raster-image";

type WorkbenchTab = "preview" | "details";
type UploadPhase = "idle" | "issuing_intent" | "putting_object" | "verifying_asset";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function getStageIndex(stage: string): number {
  const idx = DEMO_PIPELINE_STAGES.findIndex((item) => item.key === stage);
  return idx;
}

export function ProjectWorkbench({
  initialProject,
  initialAssets,
  initialJobs,
}: {
  initialProject: ProjectResponse;
  initialAssets: AssetResponse[];
  initialJobs: JobResponse[];
}) {
  const [project, setProject] = useState<ProjectResponse>(initialProject);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [isUpdatingStatus, startStatusTransition] = useTransition();

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [localPreview, setLocalPreview] = useState<ValidatedImageMeta | null>(
    null,
  );
  const [persistedAsset, setPersistedAsset] = useState<AssetResponse | null>(
    () => initialAssets.find((item) => item.processing_status === "ready") ?? initialAssets[0] ?? null,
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
  const [jobTriggerError, setJobTriggerError] = useState<string | null>(null);
  const [isEnqueueingJob, setIsEnqueueingJob] = useState(false);
  const [simulateTransientFailure, setSimulateTransientFailure] =
    useState(false);

  const [activeTab, setActiveTab] = useState<WorkbenchTab>("preview");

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
      return 350;
    },
  });

  async function enqueueDemoJob(
    assetId: string | null,
    forceFailures?: number,
  ) {
    setJobTriggerError(null);
    setInitialJobSnapshot(undefined);
    setActiveJobId(null);
    setIsEnqueueingJob(true);
    try {
      const failures = forceFailures ?? (simulateTransientFailure ? 1 : 0);
      const idempotencyKey = `demo-${project.id}-${assetId ?? "none"}-${failures}-${Date.now()}`;
      const response = await fetch(`/api/projects/${project.id}/jobs/demo`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify({
          assetId,
          simulateFailures: failures,
          stepDelayMs: 250,
        }),
      });
      const body = (await response.json()) as JobResponse & { detail?: string };
      if (!response.ok) {
        setJobTriggerError(body.detail ?? "Unable to enqueue background job.");
        return;
      }
      setInitialJobSnapshot(body);
      setActiveJobId(body.id);
    } catch {
      setJobTriggerError("Network error while creating durable job.");
    } finally {
      setIsEnqueueingJob(false);
    }
  }

  async function handleUploadAndVerify(startJobAfter: boolean) {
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
        {
          method: "POST",
        },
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

      if (startJobAfter) {
        await enqueueDemoJob(assetBody.id);
      }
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
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      setActiveTab((prev) => (prev === "preview" ? "details" : "preview"));
    }
  }

  const jobStatus = jobQuery.data;
  const activeStageIndex = jobStatus ? getStageIndex(jobStatus.stage) : -1;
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

      {/* Phase 4 architecture notice */}
      <aside
        aria-label="Phase 4 pipeline scope"
        className="mt-5 flex flex-wrap items-start justify-between gap-3 rounded-lg border border-verified/30 bg-card px-4 py-3 text-xs text-foreground"
      >
        <div className="space-y-0.5">
          <p className="flex items-center gap-1.5 font-semibold text-foreground">
            <ShieldCheck
              className="size-4 text-verified"
              aria-hidden="true"
            />
            Phase 4 Storage & Durable Queue Active
          </p>
          <p className="text-muted-foreground">
            Uploads use short-lived presigned S3/MinIO PUT URLs, server-side
            Pillow decode &amp; EXIF stripping, SHA-256 checksums, PostgreSQL
            transactional outbox events, and live ARQ worker job polling. OCR,
            region detection, and Gemini code generation arrive in Phases 5–6.
          </p>
        </div>
        <Badge
          variant="outline"
          className="border-verified/40 bg-background text-verified"
        >
          MinIO + ARQ live
        </Badge>
      </aside>

      {/* Two-column workbench */}
      <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(320px,420px)_1fr] lg:items-start">
        {/* Left rail: upload & real job queue */}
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
                Direct presigned upload to MinIO with server EXIF stripping and
                SHA-256 verification.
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
                  disabled={isUploading || isEnqueueingJob}
                  onClick={() => void handleUploadAndVerify(true)}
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
                      Upload &amp; run demo job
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
                      · {persistedAsset.normalized_mime_type ?? persistedAsset.mime_type}
                    </p>
                  </div>
                  <Badge variant="outline" className="text-[10px]">
                    {persistedAsset.processing_status}
                  </Badge>
                </div>

                <label className="flex items-center gap-2 text-xs text-muted-foreground">
                  <input
                    type="checkbox"
                    checked={simulateTransientFailure}
                    onChange={(event) =>
                      setSimulateTransientFailure(event.target.checked)
                    }
                    className="size-3.5 rounded border-input accent-signal"
                  />
                  Simulate transient failure (tests bounded ARQ retry)
                </label>

                <Button
                  type="button"
                  size="sm"
                  disabled={isEnqueueingJob || isJobRunning}
                  onClick={() => void enqueueDemoJob(persistedAsset.id)}
                  className="w-full gap-1.5"
                >
                  {isEnqueueingJob || isJobRunning ? (
                    <>
                      <Loader2
                        className="size-3.5 animate-spin"
                        aria-hidden="true"
                      />
                      Running ARQ job...
                    </>
                  ) : (
                    <>
                      <Play className="size-3.5" aria-hidden="true" />
                      Run demo queue job
                    </>
                  )}
                </Button>
              </div>
            ) : null}
          </section>

          {/* Durable job progress */}
          <section
            aria-label="Job queue lifecycle"
            className="rounded-lg border border-border bg-card p-5"
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-card-foreground">
                Durable job lifecycle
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
              aria-label="Background job progress"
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
              {DEMO_PIPELINE_STAGES.map((stage, index) => {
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

            {jobStatus?.status === "retrying" ? (
              <p
                role="status"
                className="mt-4 rounded-md border border-signal/30 bg-accent/60 p-3 text-xs text-foreground"
              >
                Retry {jobStatus.retries}/{jobStatus.max_retries} scheduled (
                <span className="font-mono">{jobStatus.error_code}</span>).
                Worker will resume shortly.
              </p>
            ) : null}

            {jobStatus?.status === "failed" ? (
              <div
                role="alert"
                className="mt-4 space-y-2 rounded-md border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive"
              >
                <p className="font-semibold">{jobStatus.error_code}</p>
                <p>{jobStatus.error_detail}</p>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    void enqueueDemoJob(persistedAsset?.id ?? null, 0)
                  }
                  className="gap-1.5 bg-card text-foreground"
                >
                  <RotateCcw className="size-3.5" aria-hidden="true" />
                  Retry clean job
                </Button>
              </div>
            ) : null}
          </section>
        </div>

        {/* Right workspace: preview & persisted asset/job inspector */}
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
                id="tab-details"
                aria-selected={activeTab === "details"}
                aria-controls="panel-details"
                onClick={() => setActiveTab("details")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  activeTab === "details"
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                }`}
              >
                Asset &amp; queue inspector
              </button>
            </div>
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
                    upload directly to MinIO, strip EXIF metadata, and inspect
                    the normalized image.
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
          ) : (
            <div
              role="tabpanel"
              id="panel-details"
              aria-labelledby="tab-details"
              className="p-4 sm:p-6"
            >
              {!persistedAsset && !jobStatus ? (
                <div className="flex min-h-[360px] flex-col items-center justify-center rounded-md border border-dashed border-border bg-background/60 px-6 py-12 text-center">
                  <p className="text-sm font-medium text-foreground">
                    No persisted asset or job record yet
                  </p>
                  <p className="mt-1 max-w-md text-xs text-muted-foreground">
                    Upload a screenshot and start the demo job to inspect the
                    server-verified PNG attributes, SHA-256 checksum, and ARQ
                    execution state.
                  </p>
                </div>
              ) : (
                <div className="space-y-6">
                  {persistedAsset ? (
                    <div className="space-y-3">
                      <h3 className="text-xs font-semibold text-foreground">
                        Server-normalized asset record
                      </h3>
                      <div className="grid gap-3 sm:grid-cols-4">
                        <div className="rounded-md border border-border bg-background p-3">
                          <p className="text-[11px] text-muted-foreground">
                            Dimensions
                          </p>
                          <p className="mt-1 font-mono text-sm font-medium tabular-nums text-foreground">
                            {persistedAsset.width}×{persistedAsset.height}
                          </p>
                        </div>
                        <div className="rounded-md border border-border bg-background p-3">
                          <p className="text-[11px] text-muted-foreground">
                            Color mode
                          </p>
                          <p className="mt-1 font-mono text-sm font-medium text-foreground">
                            {persistedAsset.color_mode ?? "RGB"}
                          </p>
                        </div>
                        <div className="rounded-md border border-border bg-background p-3">
                          <p className="text-[11px] text-muted-foreground">
                            EXIF stripped
                          </p>
                          <p className="mt-1 font-mono text-sm font-medium text-foreground">
                            {persistedAsset.exif_stripped ? "yes" : "no"}
                          </p>
                        </div>
                        <div className="rounded-md border border-border bg-background p-3">
                          <p className="text-[11px] text-muted-foreground">
                            Orientation fixed
                          </p>
                          <p className="mt-1 font-mono text-sm font-medium text-foreground">
                            {persistedAsset.orientation_normalized
                              ? "yes"
                              : "no change"}
                          </p>
                        </div>
                      </div>
                    </div>
                  ) : null}

                  {jobStatus ? (
                    <div className="space-y-3">
                      <h3 className="text-xs font-semibold text-foreground">
                        Persisted job state
                      </h3>
                      <dl className="grid gap-3 rounded-md border border-border bg-background p-4 text-xs sm:grid-cols-3">
                        <div>
                          <dt className="text-[11px] text-muted-foreground">
                            Job ID
                          </dt>
                          <dd className="mt-1 truncate font-mono text-foreground">
                            {jobStatus.id}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-[11px] text-muted-foreground">
                            Stage &amp; progress
                          </dt>
                          <dd className="mt-1 font-mono text-foreground">
                            {jobStatus.stage} ({jobStatus.progress}%)
                          </dd>
                        </div>
                        <div>
                          <dt className="text-[11px] text-muted-foreground">
                            Retries
                          </dt>
                          <dd className="mt-1 font-mono tabular-nums text-foreground">
                            {jobStatus.retries} / {jobStatus.max_retries}
                          </dd>
                        </div>
                      </dl>
                    </div>
                  ) : null}

                  <p className="text-[11px] text-muted-foreground">
                    Vision OCR, UI element detection, and Gemini DesignSpec
                    synthesis are intentionally deferred to Phases 5–6.
                  </p>
                </div>
              )}
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
