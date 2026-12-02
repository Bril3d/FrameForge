import Link from "next/link";

export default function ProjectNotFound() {
  return (
    <main
      id="main-content"
      className="mx-auto flex min-h-screen w-full max-w-xl flex-col justify-center px-6 py-16"
    >
      <div className="rounded-lg border border-border bg-card p-6">
        <p className="font-mono text-xs text-muted-foreground">404</p>
        <h1 className="mt-1 text-xl font-semibold text-foreground">
          Project not found
        </h1>
        <p className="mt-2 text-sm text-muted-foreground">
          This project either does not exist or belongs to another account.
        </p>
        <div className="mt-5">
          <Link
            href="/"
            className="inline-flex h-9 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/90"
          >
            Back to projects
          </Link>
        </div>
      </div>
    </main>
  );
}
