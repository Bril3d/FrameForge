import { NextResponse, type NextRequest } from "next/server";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

function normalizeOrigin(raw: string | null): string | null {
  if (!raw) return null;
  try {
    return new URL(raw).origin;
  } catch {
    return null;
  }
}

function resolveAllowedOrigins(request: NextRequest): Set<string> {
  const allowed = new Set<string>();
  const requestOrigin = request.nextUrl.origin;
  if (requestOrigin && requestOrigin !== "null") {
    allowed.add(requestOrigin);
  }
  const forwardedHost = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  const forwardedProto = request.headers.get("x-forwarded-proto") ?? request.nextUrl.protocol.replace(":", "");
  if (forwardedHost) {
    allowed.add(`${forwardedProto}://${forwardedHost}`);
  }
  const envOrigins = (process.env.APP_ORIGINS ?? "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  for (const origin of envOrigins) {
    allowed.add(origin);
  }
  if (process.env.BETTER_AUTH_URL) {
    const authOrigin = normalizeOrigin(process.env.BETTER_AUTH_URL);
    if (authOrigin) allowed.add(authOrigin);
  }
  return allowed;
}

/**
 * CSRF defense-in-depth for cookie-authenticated API mutations under /api/*.
 * Rejects state-changing requests carrying a mismatched Origin or Referer header.
 */
export function proxy(request: NextRequest) {
  if (!request.nextUrl.pathname.startsWith("/api/")) {
    return NextResponse.next();
  }
  if (SAFE_METHODS.has(request.method)) {
    return NextResponse.next();
  }

  const origin = normalizeOrigin(request.headers.get("origin"));
  const refererOrigin = normalizeOrigin(request.headers.get("referer"));
  const candidate = origin ?? refererOrigin;

  // Reject browser cross-site mutations whose Origin/Referer does not match trusted app origins.
  if (candidate !== null) {
    const allowed = resolveAllowedOrigins(request);
    if (!allowed.has(candidate)) {
      return NextResponse.json(
        {
          error: "csrf_origin_mismatch",
          detail: "Cross-origin state-changing requests are forbidden.",
        },
        { status: 403 },
      );
    }
  } else if (request.headers.get("sec-fetch-site") === "cross-site") {
    return NextResponse.json(
      {
        error: "csrf_cross_site_blocked",
        detail: "Cross-site state-changing requests are forbidden.",
      },
      { status: 403 },
    );
  }

  return NextResponse.next();
}

export const config = {
  matcher: ["/api/:path*"],
};

