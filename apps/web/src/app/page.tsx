import { Suspense } from "react";
import { headers } from "next/headers";
import Link from "next/link";

import { createProjectAction, deleteProjectAction } from "@/app/actions/projects";
import { SignOutButton } from "@/components/auth/sign-out-button";
import { Button } from "@/components/ui/button";
import { auth } from "@/lib/auth";
import { getAuthenticatedBackendClient } from "@/lib/backend-api";

async function DashboardContent() {
  const session = await auth.api.getSession({
    headers: await headers(),
  });

  if (!session) {
    return (
      <section className="rounded-xl border border-border bg-card p-6">
        <h2 className="text-lg font-medium text-card-foreground">
          Authentication required
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Sign in or register to create and manage projects backed by
          PostgreSQL and JWKS-verified FastAPI APIs.
        </p>
        <div className="mt-4 flex flex-wrap gap-3">
          <Link
            href="/sign-in"
            className="inline-flex h-9 items-center justify-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground"
          >
            Sign in
          </Link>
          <Link
            href="/sign-up"
            className="inline-flex h-9 items-center justify-center rounded-md border border-border bg-background px-4 text-sm font-medium text-foreground"
          >
            Create account
          </Link>
        </div>
      </section>
    );
  }

  const client = await getAuthenticatedBackendClient();
  const projectsResponse = client
    ? await client.GET("/api/v1/projects")
    : null;
  const projects = projectsResponse?.data?.items ?? [];

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-border bg-card p-5">
        <div>
          <p className="text-sm font-medium text-card-foreground">
            Signed in as {session.user.name || session.user.email}
          </p>
          <p className="font-mono text-xs text-muted-foreground">
            {session.user.email}
          </p>
        </div>
        <SignOutButton />
      </section>

      <section className="rounded-xl border border-border bg-card p-5">
        <h2 className="text-base font-medium text-card-foreground">
          Create Project
        </h2>
        <form
          action={createProjectAction}
          className="mt-4 grid gap-3 sm:grid-cols-[1fr_1fr_auto]"
        >
          <input
            name="name"
            type="text"
            required
            maxLength={160}
            placeholder="Project name"
            className="rounded-md border border-input bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-ring"
          />
          <input
            name="description"
            type="text"
            maxLength={2000}
            placeholder="Optional description"
            className="rounded-md border border-input bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-ring"
          />
          <Button type="submit">New project</Button>
        </form>
      </section>

      <section className="space-y-3">
        <h2 className="text-base font-medium text-foreground">
          Your Projects ({projects.length})
        </h2>
        {projectsResponse?.error ? (
          <p className="rounded-lg border border-destructive/30 bg-destructive/10 p-4 text-sm text-destructive">
            Unable to load projects from the backend API.
          </p>
        ) : projects.length === 0 ? (
          <p className="rounded-lg border border-border bg-card p-5 text-sm text-muted-foreground">
            No projects yet. Create your first project above.
          </p>
        ) : (
          <ul className="grid gap-3">
            {projects.map((project) => (
              <li
                key={project.id}
                className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-card p-4"
              >
                <div>
                  <p className="font-medium text-card-foreground">
                    {project.name}
                  </p>
                  {project.description && (
                    <p className="mt-0.5 text-sm text-muted-foreground">
                      {project.description}
                    </p>
                  )}
                  <p className="mt-1 font-mono text-xs text-muted-foreground">
                    {project.status} · {project.target_framework}
                  </p>
                </div>
                <form action={deleteProjectAction}>
                  <input type="hidden" name="projectId" value={project.id} />
                  <Button type="submit" variant="outline" size="sm">
                    Delete
                  </Button>
                </form>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

export default function HomePage() {
  return (
    <main className="mx-auto flex min-h-screen w-full max-w-4xl flex-col justify-center gap-8 px-6 py-16">
      <header className="space-y-2">
        <p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">
          Phase 2 · Identity & Ownership
        </p>
        <h1 className="text-4xl font-semibold tracking-tight text-foreground">
          FrameForge AI
        </h1>
      </header>

      <Suspense
        fallback={
          <div className="rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground">
            Loading workspace session...
          </div>
        }
      >
        <DashboardContent />
      </Suspense>
    </main>
  );
}
