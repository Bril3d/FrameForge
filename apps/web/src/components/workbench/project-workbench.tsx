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
  Trash2,
} from "lucide-react";

import type { ProjectResponse } from "@frameforge/api-client";

import { updateProjectStatusAction } from "@/app/actions/projects";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  mockAnalysisAdapter,
  PIPELINE_STAGES,
  validateRasterImageFile,
  type MockAnalysisResult,
  type MockJobStatus,
  type ValidatedImageMeta,
} from "@/lib/adapters/mock-analysis-adapter";

interface ActiveMockJob {
  jobId: string;
  objectKey: string;
  startedAtMs: number;
  simulateFailure: boolean;
}

type WorkbenchTab = "preview" | "observations";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function ProjectWorkbench({
  initialProject,
}: {
  initialProject: ProjectResponse;
}) {
  const [project, setProject] = useState<ProjectResponse>(initialProject);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [isUpdatingStatus, startStatusTransition] = useTransition();

  const [selectedAsset, setSelectedAsset] = useState<ValidatedImageMeta | null>(
    null,
  );
  const [validationError, setValidationError] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isValidatingFile, setIsValidatingFile] = useState(false);

  const [activeJob, setActiveJob] = useState<ActiveMockJob | null>(null);
  const [simulateFailure, setSimulateFailure] = useState(false);
  const [activeTab, setActiveTab] = useState<WorkbenchTab>("preview");
  const [showRegionOverlay, setShowRegionOverlay] = useState(true);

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

  const clearSelectedAsset = useCallback(() => {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current);
      previewUrlRef.current = null;
    }
    setSelectedAsset(null);
    setActiveJob(null);
    setValidationError(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  }, []);

  const handleFile = useCallback(async (file: File | undefined | null) => {
    if (!file) return;
    setIsValidatingFile(true);
    setValidationError(null);
    setActiveJob(null);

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
    setSelectedAsset(result.meta);
    setActiveTab("preview");
  }, []);

  const jobQuery = useQuery<MockJobStatus>({
    queryKey: [
      "mock-analysis-job",
      project.id,
      activeJob?.jobId ?? null,
      activeJob?.startedAtMs ?? null,
      activeJob?.simulateFailure ?? false,
    ],
    enabled: activeJob !== null,
    queryFn: async () => {
      if (!activeJob) {
        throw new Error("No active mock job");
      }
      return mockAnalysisAdapter.pollMockJob({
        jobId: activeJob.jobId,
        projectId: project.id,
        startedAtMs: activeJob.startedAtMs,
        simulateFailure: activeJob.simulateFailure,
      });
    },
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === "completed" || status === "failed") {
        return false;
      }
      return 200;
    },
  });

  const analysisResult: MockAnalysisResult | null = useMemo(() => {
    if (!selectedAsset || jobQuery.data?.status !== "completed") {
      return null;
    }
    return mockAnalysisAdapter.buildMockAnalysis({
      projectId: project.id,
      asset: selectedAsset,
    });
  }, [project.id, selectedAsset, jobQuery.data?.status]);

  async function handleStartMockAnalysis(forceFailure?: boolean) {
    if (!selectedAsset) return;
    if (forceFailure !== undefined) {
      setSimulateFailure(forceFailure);
    }
    const shouldFail = forceFailure ?? simulateFailure;
    const started = await mockAnalysisAdapter.startMockPipeline({
      projectId: project.id,
      asset: selectedAsset,
      simulateFailure: shouldFail,
    });
    setActiveJob({
      jobId: started.jobId,
      objectKey: started.objectKey,
      startedAtMs: Date.now(),
      simulateFailure: started.simulateFailure,
    });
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
      setActiveTab((prev) =>
        prev === "preview" ? "observations" : "preview",
      );
    }
  }

  const jobStatus = jobQuery.data;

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
            <Badge variant={project.status === "active" ? "default" : "secondary"}>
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

      {/* Explicit mock boundary notice */}
      <aside
        aria-label="Phase 3 integration boundary"
        className="mt-5 flex flex-wrap items-start justify-between gap-3 rounded-lg border border-signal/25 bg-accent/60 px-4 py-3 text-xs text-foreground"
      >
        <div className="space-y-0.5">
          <p className="font-semibold text-accent-foreground">
            Phase 3 Mock Boundary Active
          </p>
          <p className="text-muted-foreground">
            Project metadata is persisted via FastAPI PostgreSQL endpoints.
            Screenshot storage intents, background worker jobs, and vision
            observations are simulated locally by{" "}
            <code className="rounded bg-card px-1 py-0.5 font-mono text-[11px]">
              mock-analysis-adapter.ts
            </code>{" "}
            until Phases 4–5.
          </p>
        </div>
        <Badge variant="outline" className="border-signal/40 bg-card text-accent-foreground">
          Mocked analysis
        </Badge>
      </aside>

      {/* Two-column workbench */}
      <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(320px,400px)_1fr] lg:items-start">
        {/* Left rail: upload & job stages */}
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
              className={`mt-3 flex cursor-pointer flex-col items-center justify-center rounded-md border-2 border-dashed px-4 py-8 text-center transition-colors ${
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
                  ? "Decoding raster image..."
                  : "Drop screenshot or browse files"}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                Supports desktop or mobile captures. SVG and animated GIF are
                blocked.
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

            {validationError ? (
              <div
                role="alert"
                className="mt-3 flex items-start gap-2 rounded-md border border-destructive/35 bg-destructive/10 px-3 py-2.5 text-xs text-destructive"
              >
                <FileWarning className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                <div>
                  <p className="font-medium">Upload rejected</p>
                  <p className="mt-0.5">{validationError}</p>
                </div>
              </div>
            ) : null}

            {selectedAsset ? (
              <div className="mt-4 space-y-3 rounded-md border border-border bg-background p-3.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-xs font-medium text-foreground">
                      {selectedAsset.fileName}
                    </p>
                    <p className="mt-0.5 font-mono text-[11px] tabular-nums text-muted-foreground">
                      {selectedAsset.width}×{selectedAsset.height}px ·{" "}
                      {formatBytes(selectedAsset.byteSize)} ·{" "}
                      {selectedAsset.mimeType}
                    </p>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    aria-label="Clear selected screenshot"
                    onClick={clearSelectedAsset}
                  >
                    <Trash2 className="size-3.5" aria-hidden="true" />
                  </Button>
                </div>

                <label className="flex items-center gap-2 text-xs text-muted-foreground">
                  <input
                    type="checkbox"
                    checked={simulateFailure}
                    onChange={(event) => setSimulateFailure(event.target.checked)}
                    className="size-3.5 rounded border-input accent-signal"
                  />
                  Simulate stage failure (error-state check)
                </label>

                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    size="sm"
                    disabled={
                      jobStatus?.status === "queued" ||
                      jobStatus?.status === "running"
                    }
                    onClick={() => void handleStartMockAnalysis()}
                    className="flex-1 gap-1.5"
                  >
                    {jobStatus?.status === "queued" ||
                    jobStatus?.status === "running" ? (
                      <>
                        <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                        Analyzing...
                      </>
                    ) : (
                      <>
                        <Play className="size-3.5" aria-hidden="true" />
                        Run mocked analysis
                      </>
                    )}
                  </Button>
                </div>
              </div>
            ) : null}
          </section>

          {/* Job progress */}
          <section
            aria-label="Pipeline progress"
            className="rounded-lg border border-border bg-card p-5"
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-card-foreground">
                Pipeline stages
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
              aria-label="Analysis job progress"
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
              {PIPELINE_STAGES.map((stage, index) => {
                const isCompleted =
                  jobStatus?.completedStages.includes(stage.key) ?? false;
                const isActive =
                  jobStatus &&
                  (jobStatus.status === "queued" ||
                    jobStatus.status === "running") &&
                  jobStatus.currentStage === stage.key;
                const isFailed =
                  jobStatus?.status === "failed" &&
                  jobStatus.currentStage === stage.key;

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

            {jobStatus?.status === "failed" ? (
              <div
                role="alert"
                className="mt-4 space-y-2 rounded-md border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive"
              >
                <p className="font-semibold">{jobStatus.errorCode}</p>
                <p>{jobStatus.errorDetail}</p>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => void handleStartMockAnalysis(false)}
                  className="gap-1.5 bg-card text-foreground"
                >
                  <RotateCcw className="size-3.5" aria-hidden="true" />
                  Retry without failure
                </Button>
              </div>
            ) : null}
          </section>
        </div>

        {/* Right workspace: image preview & mocked analysis inspection */}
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
                Analysis observations (mocked)
              </button>
            </div>

            {analysisResult && activeTab === "preview" ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setShowRegionOverlay((prev) => !prev)}
                className="gap-1.5"
              >
                {showRegionOverlay ? (
                  <>
                    <EyeOff className="size-3.5" aria-hidden="true" />
                    Hide regions
                  </>
                ) : (
                  <>
                    <Eye className="size-3.5" aria-hidden="true" />
                    Show regions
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
              {!selectedAsset ? (
                <div className="flex min-h-[360px] flex-col items-center justify-center rounded-md border border-dashed border-border bg-background/60 px-6 py-12 text-center">
                  <Layers
                    className="size-8 text-muted-foreground"
                    aria-hidden="true"
                  />
                  <h3 className="mt-3 text-sm font-semibold text-foreground">
                    No screenshot loaded
                  </h3>
                  <p className="mt-1 max-w-sm text-xs text-muted-foreground">
                    Upload a PNG, JPEG, or WebP UI reference in the intake panel
                    to inspect its decoded resolution and run mocked layout
                    analysis.
                  </p>
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="relative mx-auto w-fit overflow-hidden rounded-md border border-border bg-background">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={selectedAsset.previewUrl}
                      alt={`Uploaded UI screenshot ${selectedAsset.fileName}`}
                      className="block max-h-[540px] w-auto max-w-full object-contain"
                    />
                    {analysisResult && showRegionOverlay ? (
                      <div
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-0"
                      >
                        {analysisResult.detectedRegions.map((region) => (
                          <div
                            key={region.id}
                            style={{
                              left: `${region.bboxNormalized.x * 100}%`,
                              top: `${region.bboxNormalized.y * 100}%`,
                              width: `${region.bboxNormalized.w * 100}%`,
                              height: `${region.bboxNormalized.h * 100}%`,
                            }}
                            className="absolute border-2 border-signal bg-signal/10"
                          >
                            <span className="inline-block bg-signal px-1.5 py-0.5 font-mono text-[10px] font-medium text-signal-foreground">
                              {region.componentCandidate}
                            </span>
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </div>

                  {activeJob ? (
                    <p className="font-mono text-[11px] text-muted-foreground">
                      Mock object key: {activeJob.objectKey}
                    </p>
                  ) : null}
                </div>
              )}
            </div>
          ) : (
            <div
              role="tabpanel"
              id="panel-observations"
              aria-labelledby="tab-observations"
              className="p-4 sm:p-6"
            >
              {!analysisResult ? (
                <div className="flex min-h-[360px] flex-col items-center justify-center rounded-md border border-dashed border-border bg-background/60 px-6 py-12 text-center">
                  <p className="text-sm font-medium text-foreground">
                    Analysis observations not generated yet
                  </p>
                  <p className="mt-1 max-w-md text-xs text-muted-foreground">
                    Upload a valid screenshot and click{" "}
                    <span className="font-medium text-foreground">
                      Run mocked analysis
                    </span>{" "}
                    to inspect simulated OCR blocks and component region
                    candidates.
                  </p>
                </div>
              ) : (
                <div className="space-y-6">
                  <div className="grid gap-3 sm:grid-cols-4">
                    <div className="rounded-md border border-border bg-background p-3">
                      <p className="text-[11px] text-muted-foreground">
                        Orientation
                      </p>
                      <p className="mt-1 font-mono text-sm font-medium text-foreground">
                        {analysisResult.orientation}
                      </p>
                    </div>
                    <div className="rounded-md border border-border bg-background p-3">
                      <p className="text-[11px] text-muted-foreground">
                        Dimensions
                      </p>
                      <p className="mt-1 font-mono text-sm font-medium tabular-nums text-foreground">
                        {analysisResult.imageDimensions.width}×
                        {analysisResult.imageDimensions.height}
                      </p>
                    </div>
                    <div className="rounded-md border border-border bg-background p-3">
                      <p className="text-[11px] text-muted-foreground">
                        Est. grid columns
                      </p>
                      <p className="mt-1 font-mono text-sm font-medium tabular-nums text-foreground">
                        {analysisResult.layoutObservations.gridColumnsEstimate}
                      </p>
                    </div>
                    <div className="rounded-md border border-border bg-background p-3">
                      <p className="text-[11px] text-muted-foreground">
                        Primary axis
                      </p>
                      <p className="mt-1 font-mono text-sm font-medium text-foreground">
                        {analysisResult.layoutObservations.primaryAxis}
                      </p>
                    </div>
                  </div>

                  <div>
                    <h3 className="text-xs font-semibold text-foreground">
                      Detected UI region candidates (mocked)
                    </h3>
                    <div className="mt-2 rounded-md border border-border">
                      <div className="hidden overflow-x-auto sm:block">
                        <table className="w-full text-left text-xs">
                          <thead className="border-b border-border bg-muted/60 text-muted-foreground">
                            <tr>
                              <th className="px-3 py-2 font-medium">Component</th>
                              <th className="px-3 py-2 font-medium">Region</th>
                              <th className="px-3 py-2 font-medium">Normalized box</th>
                              <th className="px-3 py-2 text-right font-medium">
                                Confidence
                              </th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-border">
                            {analysisResult.detectedRegions.map((region) => (
                              <tr key={region.id}>
                                <td className="px-3 py-2 font-mono font-medium text-foreground">
                                  {region.componentCandidate}
                                </td>
                                <td className="px-3 py-2 text-muted-foreground">
                                  {region.label}
                                </td>
                                <td className="px-3 py-2 font-mono text-[11px] tabular-nums text-muted-foreground">
                                  ({region.bboxNormalized.x.toFixed(2)},{" "}
                                  {region.bboxNormalized.y.toFixed(2)},{" "}
                                  {region.bboxNormalized.w.toFixed(2)},{" "}
                                  {region.bboxNormalized.h.toFixed(2)})
                                </td>
                                <td className="px-3 py-2 text-right font-mono tabular-nums text-foreground">
                                  {(region.confidence * 100).toFixed(0)}%
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      <ul className="divide-y divide-border sm:hidden">
                        {analysisResult.detectedRegions.map((region) => (
                          <li key={region.id} className="space-y-1 p-3 text-xs">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-mono font-medium text-foreground">
                                {region.componentCandidate}
                              </span>
                              <span className="font-mono tabular-nums text-foreground">
                                {(region.confidence * 100).toFixed(0)}%
                              </span>
                            </div>
                            <p className="text-muted-foreground">{region.label}</p>
                            <p className="font-mono text-[11px] tabular-nums text-muted-foreground">
                              ({region.bboxNormalized.x.toFixed(2)},{" "}
                              {region.bboxNormalized.y.toFixed(2)},{" "}
                              {region.bboxNormalized.w.toFixed(2)},{" "}
                              {region.bboxNormalized.h.toFixed(2)})
                            </p>
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>

                  <div>
                    <h3 className="text-xs font-semibold text-foreground">
                      OCR reading-order blocks (mocked)
                    </h3>
                    <ul className="mt-2 divide-y divide-border rounded-md border border-border">
                      {analysisResult.ocrBlocks.map((block) => (
                        <li
                          key={block.id}
                          className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-xs"
                        >
                          <div className="flex items-center gap-2.5">
                            <span className="inline-flex size-5 items-center justify-center rounded bg-muted font-mono text-[11px] font-medium text-foreground">
                              {block.readingOrder}
                            </span>
                            <span className="text-foreground">{block.text}</span>
                          </div>
                          <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                            conf {(block.confidence * 100).toFixed(0)}%
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>

                  <p className="text-[11px] text-muted-foreground">
                    {analysisResult.mockBoundaryNotice}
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
