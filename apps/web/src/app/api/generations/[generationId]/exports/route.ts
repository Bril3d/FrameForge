import { NextResponse } from "next/server";
import { z } from "zod";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const GenerationIdSchema = z.string().uuid();

export async function POST(
  _request: Request,
  context: { params: Promise<{ generationId: string }> },
) {
  const client = await getAuthenticatedBackendClient();
  if (!client) {
    return NextResponse.json(
      { error: "authentication_required", detail: "Session expired." },
      { status: 401 },
    );
  }

  const { generationId } = await context.params;
  const parsedId = GenerationIdSchema.safeParse(generationId);
  if (!parsedId.success) {
    return NextResponse.json(
      { error: "validation_error", detail: "Invalid generation ID." },
      { status: 422 },
    );
  }

  const { data, error, response } = await client.POST(
    "/api/v1/generations/{generation_id}/exports",
    {
      params: {
        path: { generation_id: parsedId.data },
      },
    },
  );

  if (error || !data) {
    return NextResponse.json(
      error ?? {
        error: "export_failed",
        detail: "Unable to create safe ZIP export.",
      },
      { status: response.status || 500 },
    );
  }

  return NextResponse.json(data, { status: 201 });
}
