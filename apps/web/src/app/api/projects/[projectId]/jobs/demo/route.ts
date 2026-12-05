import { NextResponse } from "next/server";
import { z } from "zod";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const ProjectIdSchema = z.string().uuid();
const DemoJobBodySchema = z.object({
  assetId: z.string().uuid().nullable().optional(),
  simulateFailures: z.number().int().min(0).max(5).optional(),
  stepDelayMs: z.number().int().min(0).max(2000).optional(),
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

  let rawBody: unknown = {};
  try {
    const text = await request.text();
    rawBody = text ? JSON.parse(text) : {};
  } catch {
    return NextResponse.json(
      { error: "validation_error", detail: "Invalid JSON body." },
      { status: 422 },
    );
  }

  const parsedBody = DemoJobBodySchema.safeParse(rawBody);
  if (!parsedBody.success) {
    return NextResponse.json(
      {
        error: "validation_error",
        detail: parsedBody.error.issues[0]?.message ?? "Invalid job payload.",
      },
      { status: 422 },
    );
  }

  const idempotencyKey = request.headers.get("Idempotency-Key");
  const { data, error, response } = await client.POST(
    "/api/v1/projects/{project_id}/jobs/demo",
    {
      params: {
        path: { project_id: parsedProjectId.data },
        header: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      },
      body: {
        asset_id: parsedBody.data.assetId ?? null,
        simulate_failures: parsedBody.data.simulateFailures ?? 0,
        step_delay_ms: parsedBody.data.stepDelayMs ?? 250,
      },
    },
  );

  if (error || !data) {
    return NextResponse.json(
      error ?? { error: "job_enqueue_failed", detail: "Unable to create demo job." },
      { status: response.status || 500 },
    );
  }

  return NextResponse.json(data, { status: 202 });
}
