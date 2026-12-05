import { NextResponse } from "next/server";
import { z } from "zod";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const ProjectIdSchema = z.string().uuid();
const UploadIntentBodySchema = z.object({
  filename: z.string().trim().min(1).max(255),
  contentType: z.enum(["image/png", "image/jpeg", "image/webp"]),
  byteSize: z.number().int().positive(),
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

  const parsedBody = UploadIntentBodySchema.safeParse(rawBody);
  if (!parsedBody.success) {
    return NextResponse.json(
      {
        error: "validation_error",
        detail: parsedBody.error.issues[0]?.message ?? "Invalid upload intent.",
      },
      { status: 422 },
    );
  }

  const { data, error, response } = await client.POST(
    "/api/v1/assets/upload-intents",
    {
      body: {
        project_id: parsedProjectId.data,
        filename: parsedBody.data.filename,
        content_type: parsedBody.data.contentType,
        byte_size: parsedBody.data.byteSize,
      },
    },
  );

  if (error || !data) {
    return NextResponse.json(
      error ?? { error: "upload_intent_failed", detail: "Unable to create upload intent." },
      { status: response.status || 500 },
    );
  }

  return NextResponse.json(data, { status: 201 });
}
