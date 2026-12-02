export default function ProjectDetailLoading() {
  return (
    <div className="min-h-screen bg-background">
      <div className="h-14 border-b border-border bg-card" />
      <main className="mx-auto w-full max-w-7xl px-4 py-8 sm:px-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted" />
        <div className="mt-6 grid gap-6 lg:grid-cols-[380px_1fr]">
          <div className="h-96 animate-pulse rounded-lg border border-border bg-card" />
          <div className="h-[520px] animate-pulse rounded-lg border border-border bg-card" />
        </div>
      </main>
    </div>
  );
}
