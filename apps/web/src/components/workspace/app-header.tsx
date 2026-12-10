import Link from "next/link";

import { SignOutButton } from "@/components/auth/sign-out-button";

interface AppHeaderProps {
  userEmail?: string | null;
  userName?: string | null;
  currentProjectName?: string | null;
}

export function AppHeader({
  userEmail,
  userName,
  currentProjectName,
}: AppHeaderProps) {
  return (
    <header className="border-b border-border bg-card">
      <div className="mx-auto flex h-14 w-full max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
        <nav
          aria-label="Workspace navigation"
          className="flex min-w-0 items-center gap-2.5 text-sm"
        >
          <Link
            href="/"
            className="flex shrink-0 items-center gap-2 font-semibold tracking-tight text-foreground hover:text-signal"
          >
            <svg
              width="20"
              height="20"
              viewBox="0 0 20 20"
              fill="none"
              aria-hidden="true"
              className="shrink-0"
            >
              <rect
                x="1.5"
                y="1.5"
                width="17"
                height="17"
                rx="3"
                stroke="currentColor"
                strokeWidth="1.5"
              />
              <path
                d="M1.5 7H18.5M7.5 7V18.5"
                stroke="#0F52BA"
                strokeWidth="1.5"
              />
            </svg>
            <span>FrameForge</span>
          </Link>

          {currentProjectName ? (
            <>
              <span className="text-muted-foreground" aria-hidden="true">
                /
              </span>
              <Link
                href="/"
                className="hidden text-muted-foreground hover:text-foreground sm:inline"
              >
                Projects
              </Link>
              <span
                className="hidden text-muted-foreground sm:inline"
                aria-hidden="true"
              >
                /
              </span>
              <span className="truncate font-medium text-foreground">
                {currentProjectName}
              </span>
            </>
          ) : null}
        </nav>

        <div className="flex shrink-0 items-center gap-3">
          {userEmail ? (
            <>
              <Link
                href="/evaluations"
                className="rounded-md border border-border bg-background px-2.5 py-1 text-xs font-medium text-foreground transition-colors hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
              >
                Evaluations
              </Link>
              <div className="hidden text-right sm:block">
                <p className="text-xs font-medium text-foreground">
                  {userName || userEmail}
                </p>
                <p className="font-mono text-[11px] text-muted-foreground">
                  {userEmail}
                </p>
              </div>
              <SignOutButton />
            </>
          ) : (
            <div className="flex items-center gap-2">
              <Link
                href="/sign-in"
                className="inline-flex h-8 items-center rounded-md border border-border bg-background px-3 text-xs font-medium text-foreground hover:bg-muted"
              >
                Sign in
              </Link>
              <Link
                href="/sign-up"
                className="inline-flex h-8 items-center rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:bg-primary/90"
              >
                Create account
              </Link>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
