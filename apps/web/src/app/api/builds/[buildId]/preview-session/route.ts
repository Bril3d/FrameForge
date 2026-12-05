import { NextResponse } from "next/server";
import { z } from "zod";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const BuildIdSchema = z.string().uuid();

export async function GET(
  _request: Request,
  context: { params: Promise<{ buildId: string }> },
) {
  const client = await getAuthenticatedBackendClient();
  if (!client) {
    return NextResponse.json(
      { error: "authentication_required", detail: "Session expired." },
      { status: 401 },
    );
  }

  const { buildId } = await context.params;
  const parsedId = BuildIdSchema.safeParse(buildId);
  if (!parsedId.success) {
    return NextResponse.json(
      { error: "validation_error", detail: "Invalid build ID." },
      { status: 422 },
    );
  }

  const { data, error, response } = await client.GET(
    "/api/v1/builds/{build_id}/preview-session",
    {
      params: {
        path: { build_id: parsedId.data },
      },
    },
  );

  if (error || !data) {
    return NextResponse.json(
      error ?? {
        error: "preview_session_failed",
        detail: "Unable to create isolated preview session.",
      },
      { status: response.status || 500 },
    );
  }

  return NextResponse.json(data, { status: 200 });
}
