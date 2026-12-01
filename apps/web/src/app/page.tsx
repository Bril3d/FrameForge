import { API_PREFIX } from "@frameforge/api-client";

export default function HomePage() {
  const apiBaseUrl =
    process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-4xl flex-col justify-center gap-8 px-6 py-16">
      <section className="space-y-3">
        <p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">
          Phase 1 · Monorepo Foundation
        </p>
        <h1 className="text-4xl font-semibold tracking-tight text-foreground">
          FrameForge AI
        </h1>
        <p className="max-w-2xl text-base text-muted-foreground">
          Local development workspace is initialized. Screenshot analysis,
          authentication, DesignSpec generation, and isolated preview builds
          will be added in subsequent phases.
        </p>
      </section>

      <section className="grid gap-4 sm:grid-cols-2">
        <div className="rounded-lg border border-border bg-card p-5">
          <h2 className="text-sm font-medium text-card-foreground">
            Backend API Target
          </h2>
          <p className="mt-2 font-mono text-xs text-muted-foreground">
            {apiBaseUrl}
            {API_PREFIX}
          </p>
        </div>
        <div className="rounded-lg border border-border bg-card p-5">
          <h2 className="text-sm font-medium text-card-foreground">
            Health Endpoints
          </h2>
          <p className="mt-2 font-mono text-xs text-muted-foreground">
            {API_PREFIX}/health · {API_PREFIX}/ready
          </p>
        </div>
      </section>
    </main>
  );
}
