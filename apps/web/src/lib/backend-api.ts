import { headers } from "next/headers";

import { createFrameForgeClient } from "@frameforge/api-client";

import { auth } from "@/lib/auth";

export function getBackendBaseUrl(): string {
  return (
    process.env.BACKEND_INTERNAL_URL ??
    process.env.NEXT_PUBLIC_API_BASE_URL ??
    "http://127.0.0.1:8000"
  );
}

/**
 * Create a server-side OpenAPI client authenticated with a short-lived Better Auth JWT.
 * Session cookies and service tokens stay on the Next.js server; never expose secrets to the browser.
 */
export async function getAuthenticatedBackendClient() {
  const requestHeaders = await headers();
  const tokenResult = await auth.api.getToken({
    headers: requestHeaders,
  });

  if (!tokenResult?.token) {
    return null;
  }

  return createFrameForgeClient(getBackendBaseUrl(), {
    headers: {
      Authorization: `Bearer ${tokenResult.token}`,
    },
  });
}
