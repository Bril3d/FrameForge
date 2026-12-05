import { Suspense } from "react";
import { headers } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { z } from "zod";

import { ProjectWorkbench } from "@/components/workbench/project-workbench";
import { AppHeader } from "@/components/workspace/app-header";
import { RetryButton } from "@/components/workspace/retry-button";
import { auth } from "@/lib/auth";
import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const ProjectIdParamSchema = z.string().uuid();

async function ProjectDetailContent({
  params,
}: {
  params: Promise<{ projectId: string }>;
}) {
  const { projectId } = await params;
  const parsedId = ProjectIdParamSchema.safeParse(projectId);
  if (!parsedId.success) {
    notFound();
  }

  const session = await auth.api.getSession({
    headers: await headers(),
  });
  if (!session) {
    redirect("/sign-in");
  }

  const client = await getAuthenticatedBackendClient();
  if (!client) {
    redirect("/sign-in");
  }

  const [projectRes, assetsRes, jobsRes, analysesRes, generationsRes, buildsRes] =
    await Promise.all([
      client.GET("/api/v1/projects/{project_id}", {
        params: { path: { project_id: parsedId.data } },
      }),
      client.GET("/api/v1/projects/{project_id}/assets", {
        params: { path: { project_id: parsedId.data } },
      }),
      client.GET("/api/v1/projects/{project_id}/jobs", {
        params: { path: { project_id: parsedId.data }, query: { limit: 10 } },
      }),
      client.GET("/api/v1/projects/{project_id}/analyses", {
        params: { path: { project_id: parsedId.data } },
      }),
      client.GET("/api/v1/projects/{project_id}/generations", {
        params: { path: { project_id: parsedId.data } },
      }),
      client.GET("/api/v1/projects/{project_id}/builds", {
        params: { path: { project_id: parsedId.data } },
      }),
    ]);

  const { data: project, error, response } = projectRes;

  if (response.status === 404) {
    notFound();
  }

  if (error || !project) {
    return (
      <>
        <AppHeader
          userEmail={session.user.email}
          userName={session.user.name}
        />
        <main
          id="main-content"
          className="mx-auto w-full max-w-3xl flex-1 px-4 py-12 sm:px-6"
        >
          <section
            role="alert"
            className="rounded-lg border border-destructive/30 bg-card p-6"
          >
            <h1 className="text-lg font-semibold text-destructive">
              Unable to load project
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {error?.detail ?? "Backend API request failed."}
            </p>
            <div className="mt-4">
              <RetryButton label="Retry" />
            </div>
          </section>
        </main>
      </>
    );
  }

  return (
    <>
      <AppHeader
        userEmail={session.user.email}
        userName={session.user.name}
        currentProjectName={project.name}
      />
      <ProjectWorkbench
        initialProject={project}
        initialAssets={assetsRes.data?.items ?? []}
        initialJobs={jobsRes.data?.items ?? []}
        initialAnalyses={analysesRes.data?.items ?? []}
        initialGenerations={generationsRes.data?.items ?? []}
        initialBuilds={buildsRes.data?.items ?? []}
      />
    </>
  );
}

export default function ProjectDetailPage({
  params,
}: {
  params: Promise<{ projectId: string }>;
}) {
  return (
    <div className="flex min-h-screen flex-col bg-background">
      <Suspense
        fallback={
          <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">
            Loading project workbench...
          </div>
        }
      >
        <ProjectDetailContent params={params} />
      </Suspense>
    </div>
  );
}
