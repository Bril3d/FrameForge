import { NextResponse } from "next/server";
import { z } from "zod";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const GenerationIdSchema = z.string().uuid();

export async function POST(
  request: Request,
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

  const idempotencyKey = request.headers.get("Idempotency-Key");
  const { data, error, response } = await client.POST(
    "/api/v1/generations/{generation_id}/builds",
    {
      params: {
        path: { generation_id: parsedId.data },
        header: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      },
    },
  );

  if (error || !data) {
    return NextResponse.json(
      error ?? {
        error: "build_enqueue_failed",
        detail: "Unable to start isolated build.",
      },
      { status: response.status || 500 },
    );
  }

  return NextResponse.json(data, { status: 202 });
}
