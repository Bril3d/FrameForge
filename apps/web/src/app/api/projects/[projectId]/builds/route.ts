import { NextResponse } from "next/server";
import { z } from "zod";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const ProjectIdSchema = z.string().uuid();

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
    "/api/v1/projects/{project_id}/builds",
    {
      params: { path: { project_id: parsedProjectId.data } },
    },
  );
  if (error || !data) {
    return NextResponse.json(
      error ?? { error: "fetch_failed", detail: "Unable to list builds." },
      { status: response.status || 500 },
    );
  }
  return NextResponse.json(data, { status: 200 });
}
