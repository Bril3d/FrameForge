import { NextResponse } from "next/server";
import { z } from "zod";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const AnalysisIdSchema = z.string().uuid();

export async function GET(
  _request: Request,
  context: { params: Promise<{ analysisId: string }> },
) {
  const client = await getAuthenticatedBackendClient();
  if (!client) {
    return NextResponse.json(
      { error: "authentication_required", detail: "Session expired." },
      { status: 401 },
    );
  }

  const { analysisId } = await context.params;
  const parsedId = AnalysisIdSchema.safeParse(analysisId);
  if (!parsedId.success) {
    return NextResponse.json(
      { error: "validation_error", detail: "Invalid analysis ID." },
      { status: 422 },
    );
  }

  const { data, error, response } = await client.GET(
    "/api/v1/analyses/{analysis_id}",
    {
      params: { path: { analysis_id: parsedId.data } },
    },
  );

  if (error || !data) {
    return NextResponse.json(
      error ?? {
        error: "analysis_fetch_failed",
        detail: "Unable to load analysis output.",
      },
      { status: response.status || 500 },
    );
  }

  return NextResponse.json(data, { status: 200 });
}
