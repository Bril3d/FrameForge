import { NextResponse } from "next/server";
import { z } from "zod";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const ProjectIdSchema = z.string().uuid();
const CreateGenerationBodySchema = z.object({
  analysisId: z.string().uuid(),
});

export async function GET(
  _request: Request,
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

  const { data, error, response } = await client.GET(
    "/api/v1/projects/{project_id}/generations",
    {
      params: { path: { project_id: parsedProjectId.data } },
    },
  );
  if (error || !data) {
    return NextResponse.json(
      error ?? { error: "fetch_failed", detail: "Unable to list generations." },
      { status: response.status || 500 },
    );
  }
  return NextResponse.json(data, { status: 200 });
}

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

  const parsedBody = CreateGenerationBodySchema.safeParse(rawBody);
  if (!parsedBody.success) {
    return NextResponse.json(
      {
        error: "validation_error",
        detail:
          parsedBody.error.issues[0]?.message ?? "Valid analysisId is required.",
      },
      { status: 422 },
    );
  }

  const idempotencyKey = request.headers.get("Idempotency-Key");
  const { data, error, response } = await client.POST(
    "/api/v1/projects/{project_id}/generations",
    {
      params: {
        path: { project_id: parsedProjectId.data },
        header: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      },
      body: {
        analysis_id: parsedBody.data.analysisId,
      },
    },
  );

  if (error || !data) {
    return NextResponse.json(
      error ?? {
        error: "generation_enqueue_failed",
        detail: "Unable to start UI generation.",
      },
      { status: response.status || 500 },
    );
  }

  return NextResponse.json(data, { status: 202 });
}
