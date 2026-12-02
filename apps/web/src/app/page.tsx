import { Suspense } from "react";
import { headers } from "next/headers";
import Link from "next/link";
import { ArrowUpRight, FolderKanban } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { AppHeader } from "@/components/workspace/app-header";
import { CreateProjectPanel } from "@/components/workspace/create-project-panel";
import { DeleteProjectButton } from "@/components/workspace/delete-project-button";
import { RetryButton } from "@/components/workspace/retry-button";
import { auth } from "@/lib/auth";
import { getAuthenticatedBackendClient } from "@/lib/backend-api";

function formatUpdatedDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function statusBadgeVariant(
  status: string,
): "default" | "secondary" | "outline" {
  if (status === "active") return "default";
  if (status === "archived") return "outline";
  return "secondary";
}

async function WorkspaceContent() {
  const session = await auth.api.getSession({
    headers: await headers(),
  });

  if (!session) {
    return (
      <>
        <AppHeader />
        <main
          id="main-content"
          className="mx-auto flex w-full max-w-7xl flex-1 flex-col justify-center px-4 py-14 sm:px-6"
        >
          <div className="grid gap-10 lg:grid-cols-[1.2fr_0.8fr] lg:items-center">
            <section className="space-y-5">
              <h1 className="max-w-xl text-3xl font-semibold tracking-tight text-foreground sm:text-4xl">
                Reconstruct responsive React pages from UI screenshots
              </h1>
              <p className="max-w-xl text-base leading-relaxed text-muted-foreground">
                Upload a desktop or mobile screenshot, inspect extracted layout
                regions and OCR observations, and compile deterministic React +
                TypeScript + Tailwind output inside isolated build containers.
              </p>
              <div className="flex flex-wrap items-center gap-3 pt-1">
                <Link
                  href="/sign-in"
                  className="inline-flex h-10 items-center justify-center rounded-md bg-primary px-5 text-sm font-medium text-primary-foreground hover:bg-primary/90"
                >
                  Sign in to workspace
                </Link>
                <Link
                  href="/sign-up"
                  className="inline-flex h-10 items-center justify-center rounded-md border border-border bg-card px-5 text-sm font-medium text-foreground hover:bg-muted"
                >
                  Create account
                </Link>
              </div>
            </section>

            <aside
              aria-label="Pipeline architecture overview"
              className="rounded-lg border border-border bg-card p-6"
            >
              <h2 className="text-sm font-semibold text-card-foreground">
                Deterministic pipeline stages
              </h2>
              <ol className="mt-4 space-y-3 text-sm">
                {[
                  ["1", "Raster intake", "EXIF stripping, decode verification, SHA-256"],
                  ["2", "Vision & OCR", "Normalized bounding regions & reading order"],
                  ["3", "DesignSpec JSON", "Schema-validated allowlisted components"],
                  ["4", "Isolated build", "Sandboxed compile, Playwright eval & ZIP export"],
                ].map(([step, title, desc]) => (
                  <li
                    key={step}
                    className="flex items-start gap-3 border-b border-border pb-3 last:border-b-0 last:pb-0"
                  >
                    <span className="mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded border border-border bg-muted font-mono text-xs font-medium text-foreground">
                      {step}
                    </span>
                    <div>
                      <p className="font-medium text-foreground">{title}</p>
                      <p className="text-xs text-muted-foreground">{desc}</p>
                    </div>
                  </li>
                ))}
              </ol>
            </aside>
          </div>
        </main>
      </>
    );
  }

  const client = await getAuthenticatedBackendClient();
  const projectsResponse = client
    ? await client.GET("/api/v1/projects", {
        params: { query: { limit: 50, offset: 0 } },
      })
    : null;

  const projects = projectsResponse?.data?.items ?? [];
  const totalCount = projectsResponse?.data?.total ?? 0;
  const apiError = !client
    ? "Could not obtain a verified service token for the backend API."
    : projectsResponse?.error
      ? (projectsResponse.error.detail ?? "Unable to reach the backend projects API.")
      : null;

  return (
    <>
      <AppHeader
        userEmail={session.user.email}
        userName={session.user.name}
      />
      <main
        id="main-content"
        className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 sm:px-6 sm:py-10"
      >
        <div className="flex flex-col gap-4 border-b border-border pb-6 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-foreground">
              Projects
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Manage screenshot-to-React workspaces owned by your account.{" "}
              <span className="font-mono text-xs tabular-nums">
                ({totalCount} total)
              </span>
            </p>
          </div>
        </div>

        <div className="mt-6">
          <CreateProjectPanel defaultOpen={projects.length === 0 && !apiError} />
        </div>

        {apiError ? (
          <section
            role="alert"
            className="mt-6 flex flex-wrap items-center justify-between gap-4 rounded-lg border border-destructive/30 bg-card p-5"
          >
            <div>
              <h2 className="text-sm font-semibold text-destructive">
                Failed to load projects
              </h2>
              <p className="mt-1 text-sm text-muted-foreground">{apiError}</p>
            </div>
            <RetryButton label="Retry connection" />
          </section>
        ) : projects.length === 0 ? (
          <section className="mt-6 rounded-lg border border-dashed border-border bg-card px-6 py-12 text-center">
            <FolderKanban
              className="mx-auto size-8 text-muted-foreground"
              aria-hidden="true"
            />
            <h2 className="mt-3 text-base font-semibold text-foreground">
              No projects created yet
            </h2>
            <p className="mx-auto mt-1 max-w-md text-sm text-muted-foreground">
              Create your first project above to open the workbench and upload a
              desktop or mobile UI screenshot.
            </p>
          </section>
        ) : (
          <section aria-label="Owned projects" className="mt-6">
            <div className="overflow-hidden rounded-lg border border-border bg-card">
              <div className="hidden grid-cols-[minmax(0,2fr)_140px_110px_160px_140px] items-center gap-4 border-b border-border bg-muted/60 px-5 py-2.5 text-xs font-medium text-muted-foreground md:grid">
                <span>Project</span>
                <span>Target</span>
                <span>Status</span>
                <span>Updated</span>
                <span className="text-right">Actions</span>
              </div>

              <ul className="divide-y divide-border">
                {projects.map((project) => (
                  <li
                    key={project.id}
                    className="grid gap-3 px-4 py-4 transition-colors hover:bg-muted/30 sm:px-5 md:grid-cols-[minmax(0,2fr)_140px_110px_160px_140px] md:items-center md:gap-4"
                  >
                    <div className="min-w-0">
                      <Link
                        href={`/projects/${project.id}`}
                        className="group inline-flex max-w-full items-center gap-1.5 font-medium text-foreground hover:text-signal"
                      >
                        <span className="truncate">{project.name}</span>
                        <ArrowUpRight
                          className="size-3.5 shrink-0 text-muted-foreground group-hover:text-signal"
                          aria-hidden="true"
                        />
                      </Link>
                      {project.description ? (
                        <p className="mt-0.5 truncate text-xs text-muted-foreground">
                          {project.description}
                        </p>
                      ) : null}
                      <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                        {project.id.slice(0, 8)}
                      </p>
                    </div>

                    <div className="flex items-center justify-between gap-2 md:block">
                      <span className="text-xs text-muted-foreground md:hidden">
                        Target
                      </span>
                      <span className="font-mono text-xs text-foreground">
                        {project.target_framework}
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-2 md:block">
                      <span className="text-xs text-muted-foreground md:hidden">
                        Status
                      </span>
                      <Badge variant={statusBadgeVariant(project.status)}>
                        {project.status}
                      </Badge>
                    </div>

                    <div className="flex items-center justify-between gap-2 md:block">
                      <span className="text-xs text-muted-foreground md:hidden">
                        Updated
                      </span>
                      <time
                        dateTime={project.updated_at}
                        className="text-xs tabular-nums text-muted-foreground"
                      >
                        {formatUpdatedDate(project.updated_at)}
                      </time>
                    </div>

                    <div className="flex items-center justify-end gap-2">
                      <Link
                        href={`/projects/${project.id}`}
                        className="inline-flex h-7 items-center rounded-md border border-border bg-background px-2.5 text-xs font-medium text-foreground hover:bg-muted"
                      >
                        Open
                      </Link>
                      <DeleteProjectButton
                        projectId={project.id}
                        projectName={project.name}
                      />
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          </section>
        )}
      </main>
    </>
  );
}

export default function HomePage() {
  return (
    <div className="flex min-h-screen flex-col bg-background">
      <Suspense
        fallback={
          <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">
            Loading workspace...
          </div>
        }
      >
        <WorkspaceContent />
      </Suspense>
    </div>
  );
}
