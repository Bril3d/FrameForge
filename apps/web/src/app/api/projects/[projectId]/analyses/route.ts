import { NextResponse } from "next/server";
import { z } from "zod";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const ProjectIdSchema = z.string().uuid();
const CreateAnalysisBodySchema = z.object({
  assetId: z.string().uuid(),
});

export async function POST(
  request: Request,
  context: { params: Promise<{ projectId: string }> },
) {
  const client = await getAuthenticatedBackendClient();
  if (!client) {
    return NextResponse.json(
      { error: "authentication_required", detail: "Session expired." },
      { status: 401 },
    );
  }

  const { projectId } = await context.params;
  const parsedProjectId = ProjectIdSchema.safeParse(projectId);
  if (!parsedProjectId.success) {
    return NextResponse.json(
      { error: "validation_error", detail: "Invalid project ID." },
      { status: 422 },
    );
  }

  let rawBody: unknown;
  try {
    rawBody = await request.json();
  } catch {
    return NextResponse.json(
      { error: "validation_error", detail: "Invalid JSON body." },
      { status: 422 },
    );
  }

  const parsedBody = CreateAnalysisBodySchema.safeParse(rawBody);
  if (!parsedBody.success) {
    return NextResponse.json(
      {
        error: "validation_error",
        detail:
          parsedBody.error.issues[0]?.message ?? "Valid assetId is required.",
      },
      { status: 422 },
    );
  }

  const idempotencyKey = request.headers.get("Idempotency-Key");
  const { data, error, response } = await client.POST(
    "/api/v1/projects/{project_id}/analyses",
    {
      params: {
        path: { project_id: parsedProjectId.data },
        header: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      },
      body: {
        asset_id: parsedBody.data.assetId,
      },
    },
  );

  if (error || !data) {
    return NextResponse.json(
      error ?? {
        error: "analysis_enqueue_failed",
        detail: "Unable to start vision analysis.",
      },
      { status: response.status || 500 },
    );
  }

  return NextResponse.json(data, { status: 202 });
}
