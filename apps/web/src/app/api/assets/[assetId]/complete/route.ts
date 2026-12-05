import { NextResponse } from "next/server";
import { z } from "zod";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

const AssetIdSchema = z.string().uuid();

export async function POST(
  _request: Request,
  context: { params: Promise<{ assetId: string }> },
) {
  const client = await getAuthenticatedBackendClient();
  if (!client) {
    return NextResponse.json(
      { error: "authentication_required", detail: "Session expired." },
      { status: 401 },
    );
  }

  const { assetId } = await context.params;
  const parsedId = AssetIdSchema.safeParse(assetId);
  if (!parsedId.success) {
    return NextResponse.json(
      { error: "validation_error", detail: "Invalid asset ID." },
      { status: 422 },
    );
  }

  const { data, error, response } = await client.POST(
    "/api/v1/assets/{asset_id}/complete",
    {
      params: { path: { asset_id: parsedId.data } },
    },
  );

  if (error || !data) {
    return NextResponse.json(
      error ?? { error: "asset_complete_failed", detail: "Asset validation failed." },
      { status: response.status || 500 },
    );
  }

  return NextResponse.json(data, { status: 200 });
}
