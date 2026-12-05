import { NextResponse } from "next/server";
import { z } from "zod";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const JobIdSchema = z.string().uuid();

export async function GET(
  _request: Request,
  context: { params: Promise<{ jobId: string }> },
) {
  const client = await getAuthenticatedBackendClient();
  if (!client) {
    return NextResponse.json(
      { error: "authentication_required", detail: "Session expired." },
      { status: 401 },
    );
  }

  const { jobId } = await context.params;
  const parsedId = JobIdSchema.safeParse(jobId);
  if (!parsedId.success) {
    return NextResponse.json(
      { error: "validation_error", detail: "Invalid job ID." },
      { status: 422 },
    );
  }

  const { data, error, response } = await client.GET("/api/v1/jobs/{job_id}", {
    params: { path: { job_id: parsedId.data } },
  });

  if (error || !data) {
    return NextResponse.json(
      error ?? { error: "job_fetch_failed", detail: "Unable to fetch job status." },
      { status: response.status || 500 },
    );
  }

  return NextResponse.json(data, { status: 200 });
}
