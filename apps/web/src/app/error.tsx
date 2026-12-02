"use client";

import { Button } from "@/components/ui/button";

export default function DashboardError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <main
      id="main-content"
      className="mx-auto flex min-h-screen w-full max-w-xl flex-col justify-center gap-4 px-6 py-16"
    >
      <div className="rounded-lg border border-destructive/30 bg-card p-6">
        <h1 className="text-lg font-semibold text-foreground">
          Unable to load FrameForge workspace
        </h1>
        <p className="mt-2 text-sm text-muted-foreground">
          An unexpected error occurred while rendering this view. Check that the
          backend API is reachable and try again.
        </p>
        <div className="mt-4">
          <Button type="button" onClick={() => reset()}>
            Try again
          </Button>
        </div>
      </div>
    </main>
  );
}
