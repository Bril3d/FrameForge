import { Suspense } from "react";
import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { EvaluationsDashboard } from "@/components/evaluations/evaluations-dashboard";
import { AppHeader } from "@/components/workspace/app-header";
import { RetryButton } from "@/components/workspace/retry-button";
import { auth } from "@/lib/auth";
import { getAuthenticatedBackendClient } from "@/lib/backend-api";

async function EvaluationsContent() {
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

  let benchmarksRes;
  let runsRes;
  try {
    [benchmarksRes, runsRes] = await Promise.all([
      client.GET("/api/v1/evaluations/benchmarks"),
      client.GET("/api/v1/evaluations"),
    ]);
  } catch {
    return (
      <div className="min-h-screen bg-background">
        <AppHeader userEmail={session.user.email} userName={session.user.name} />
        <main className="mx-auto max-w-6xl px-4 py-12 sm:px-6">
          <div
            role="alert"
            className="rounded-lg border border-destructive/30 bg-destructive/5 p-6"
          >
            <h1 className="text-base font-semibold text-foreground">
              Evaluation service unreachable
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Could not reach the backend evaluations API. Ensure FastAPI is running and retry.
            </p>
            <div className="mt-4">
              <RetryButton />
            </div>
          </div>
        </main>
      </div>
    );
  }

  const benchmarks = benchmarksRes.data?.benchmarks ?? [];
  const evaluationRuns = runsRes.data?.items ?? [];

  return (
    <div className="min-h-screen bg-background">
      <AppHeader
        userEmail={session.user.email}
        userName={session.user.name}
        currentProjectName="Evaluations"
      />
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <EvaluationsDashboard
          benchmarks={benchmarks}
          evaluationRuns={evaluationRuns}
        />
      </main>
    </div>
  );
}

export default function EvaluationsPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-6xl px-4 py-12 text-sm text-muted-foreground sm:px-6">
          Loading evaluation metrics…
        </div>
      }
    >
      <EvaluationsContent />
    </Suspense>
  );
}
