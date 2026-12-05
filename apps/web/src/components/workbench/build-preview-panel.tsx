"use client";

import { useState } from "react";
import {
  AlertTriangle,
  Archive,
  Box,
  Download,
  ExternalLink,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

import type {
  AnalysisResponse,
  BuildEnqueueResponse,
  BuildListResponse,
  BuildResponse,
  ExportResponse,
  GenerationEnqueueResponse,
  GenerationListResponse,
  GenerationResponse,
  JobResponse,
  PreviewSessionResponse,
} from "@frameforge/api-client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export function BuildPreviewPanel({
  projectId,
  latestAnalysis,
  initialGenerations,
  initialBuilds,
  onJobStarted,
}: {
  projectId: string;
  latestAnalysis: AnalysisResponse | null;
  initialGenerations: GenerationResponse[];
  initialBuilds: BuildResponse[];
  onJobStarted: (job: JobResponse) => void;
}) {
  const [generations, setGenerations] =
    useState<GenerationResponse[]>(initialGenerations);
  const [builds, setBuilds] = useState<BuildResponse[]>(initialBuilds);
  const [previewSession, setPreviewSession] =
    useState<PreviewSessionResponse | null>(null);
  const [exportResult, setExportResult] = useState<ExportResponse | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const latestGeneration = generations[0] ?? null;
  const latestBuild = builds[0] ?? null;

  async function refreshLists() {
    const [genRes, buildRes] = await Promise.all([
      fetch(`/api/projects/${projectId}/generations`),
      fetch(`/api/projects/${projectId}/builds`),
    ]);
    if (genRes.ok) {
      const genData = (await genRes.json()) as GenerationListResponse;
      setGenerations(genData.items);
    }
    if (buildRes.ok) {
      const buildData = (await buildRes.json()) as BuildListResponse;
      setBuilds(buildData.items);
    }
  }

  async function handleGenerateUi() {
    if (!latestAnalysis) return;
    setActionError(null);
    setBusyAction("generate");
    try {
      const res = await fetch(`/api/projects/${projectId}/generations`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": crypto.randomUUID(),
        },
        body: JSON.stringify({ analysisId: latestAnalysis.id }),
      });
      const body = (await res.json()) as GenerationEnqueueResponse & {
        detail?: string;
      };
      if (!res.ok) {
        setActionError(body.detail ?? "Unable to enqueue UI generation.");
        return;
      }
      onJobStarted(body.job);
      await refreshLists();
    } catch {
      setActionError("Network error while starting UI generation.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleStartBuild() {
    if (!latestGeneration) return;
    setActionError(null);
    setPreviewSession(null);
    setBusyAction("build");
    try {
      const res = await fetch(
        `/api/generations/${latestGeneration.id}/builds`,
        {
          method: "POST",
          headers: {
            "Idempotency-Key": crypto.randomUUID(),
          },
        },
      );
      const body = (await res.json()) as BuildEnqueueResponse & {
        detail?: string;
      };
      if (!res.ok) {
        setActionError(body.detail ?? "Unable to start isolated build.");
        return;
      }
      onJobStarted(body.job);
      await refreshLists();
    } catch {
      setActionError("Network error while queueing build.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleLoadPreview(buildId: string) {
    setActionError(null);
    setBusyAction("preview");
    try {
      await refreshLists();
      const res = await fetch(`/api/builds/${buildId}/preview-session`);
      const body = (await res.json()) as PreviewSessionResponse & {
        detail?: string;
      };
      if (!res.ok) {
        setActionError(body.detail ?? "Unable to open preview session.");
        return;
      }
      setPreviewSession(body);
    } catch {
      setActionError("Network error while opening preview session.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleExportZip() {
    if (!latestGeneration) return;
    setActionError(null);
    setBusyAction("export");
    try {
      const res = await fetch(
        `/api/generations/${latestGeneration.id}/exports`,
        { method: "POST" },
      );
      const body = (await res.json()) as ExportResponse & { detail?: string };
      if (!res.ok) {
        setActionError(body.detail ?? "Unable to build safe ZIP export.");
        return;
      }
      setExportResult(body);
    } catch {
      setActionError("Network error while creating ZIP export.");
    } finally {
      setBusyAction(null);
    }
  }

  return (
    <div
      role="tabpanel"
      id="panel-sandbox-preview"
      aria-labelledby="tab-sandbox-preview"
      className="space-y-5 p-4 sm:p-6"
    >
      {/* Controls bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-background/70 p-4">
        <div className="space-y-1">
          <h3 className="text-sm font-semibold text-foreground">
            Isolated Build, Preview Origin &amp; Safe ZIP Export
          </h3>
          <p className="text-xs text-muted-foreground">
            Builds use the pinned React template in a networkless container (or
            explicit dev stub) and render inside an opaque-origin sandboxed
            iframe.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={
              !latestAnalysis ||
              latestAnalysis.status !== "completed" ||
              busyAction !== null
            }
            onClick={handleGenerateUi}
            className="gap-1.5"
          >
            {busyAction === "generate" ? (
              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <Sparkles className="size-3.5" aria-hidden="true" />
            )}
            Generate UI
          </Button>

          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={
              !latestGeneration ||
              latestGeneration.status !== "completed" ||
              busyAction !== null
            }
            onClick={handleStartBuild}
            className="gap-1.5"
          >
            {busyAction === "build" ? (
              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <Box className="size-3.5" aria-hidden="true" />
            )}
            Run isolated build
          </Button>

          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={!latestBuild || busyAction !== null}
            onClick={() => latestBuild && handleLoadPreview(latestBuild.id)}
            className="gap-1.5"
          >
            {busyAction === "preview" ? (
              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <ExternalLink className="size-3.5" aria-hidden="true" />
            )}
            Load preview
          </Button>

          <Button
            type="button"
            size="sm"
            disabled={
              !latestGeneration ||
              latestGeneration.status !== "completed" ||
              busyAction !== null
            }
            onClick={handleExportZip}
            className="gap-1.5"
          >
            {busyAction === "export" ? (
              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <Archive className="size-3.5" aria-hidden="true" />
            )}
            Export safe ZIP
          </Button>
        </div>
      </div>

      {actionError ? (
        <div
          role="alert"
          className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive"
        >
          {actionError}
        </div>
      ) : null}

      {/* Version & isolation status */}
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-md border border-border bg-card p-3 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium text-foreground">
              Latest DesignSpec Version
            </span>
            {latestGeneration ? (
              <Badge variant="outline" className="font-mono">
                v{latestGeneration.version} · {latestGeneration.status}
              </Badge>
            ) : (
              <span className="font-mono text-muted-foreground">none</span>
            )}
          </div>
          {latestGeneration ? (
            <p className="mt-1.5 font-mono text-[11px] text-muted-foreground">
              provider: {latestGeneration.provider_name} (
              {latestGeneration.model_version}) · repairs:{" "}
              {latestGeneration.repair_iterations}
            </p>
          ) : (
            <p className="mt-1.5 text-muted-foreground">
              Complete Vision analysis first, then click Generate UI.
            </p>
          )}
        </div>

        <div className="rounded-md border border-border bg-card p-3 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium text-foreground">
              Latest Build Sandbox
            </span>
            {latestBuild ? (
              <Badge
                variant={
                  latestBuild.isolation_verified ? "default" : "secondary"
                }
                className="gap-1 font-mono"
              >
                {latestBuild.isolation_verified ? (
                  <ShieldCheck className="size-3" aria-hidden="true" />
                ) : (
                  <ShieldAlert className="size-3" aria-hidden="true" />
                )}
                {latestBuild.sandbox_mode} · {latestBuild.status}
              </Badge>
            ) : (
              <span className="font-mono text-muted-foreground">none</span>
            )}
          </div>
          {latestBuild && !latestBuild.isolation_verified ? (
            <p className="mt-1.5 flex items-center gap-1.5 text-[11px] text-amber-600 dark:text-amber-400">
              <AlertTriangle className="size-3.5 shrink-0" aria-hidden="true" />
              Unisolated local dev stub active (blocked in production).
            </p>
          ) : null}
        </div>
      </div>

      {/* Safe ZIP Download Card */}
      {exportResult ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border bg-card p-4 text-xs">
          <div className="space-y-1">
            <p className="font-semibold text-foreground">
              Safe ZIP Archive Ready ({exportResult.file_count} files ·{" "}
              {exportResult.byte_size} bytes)
            </p>
            <p className="font-mono text-[11px] text-muted-foreground">
              SHA-256: {exportResult.sha256}
            </p>
          </div>
          <a
            href={exportResult.download_url}
            download={`frameforge-${projectId}-v${latestGeneration?.version ?? 1}.zip`}
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-2 text-xs font-medium text-primary-foreground hover:bg-primary/90"
          >
            <Download className="size-3.5" aria-hidden="true" />
            Download ZIP
          </a>
        </div>
      ) : null}

      {/* Sandboxed Isolated Preview Frame */}
      {previewSession ? (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <span className="font-mono">
              sandbox=&quot;{previewSession.sandbox_attributes.join(" ")}&quot;
            </span>
            <span className="truncate font-mono">
              {previewSession.preview_url}
            </span>
          </div>
          <iframe
            title="FrameForge Isolated Preview"
            src={previewSession.preview_url}
            sandbox={previewSession.sandbox_attributes.join(" ")}
            referrerPolicy="no-referrer"
            className="h-[460px] w-full rounded-md border border-border bg-white"
          />
        </div>
      ) : (
        <div className="flex min-h-[260px] flex-col items-center justify-center rounded-md border border-dashed border-border bg-background/60 p-6 text-center text-xs text-muted-foreground">
          Run an isolated build on a completed DesignSpec, then click Load
          preview to inspect the static bundle on the isolated preview origin.
        </div>
      )}
    </div>
  );
}
