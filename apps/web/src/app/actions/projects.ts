"use server";

import { revalidatePath } from "next/cache";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

export async function createProjectAction(formData: FormData): Promise<void> {
  const client = await getAuthenticatedBackendClient();
  if (!client) {
    return;
  }

  const name = String(formData.get("name") ?? "").trim();
  const descriptionRaw = String(formData.get("description") ?? "").trim();
  if (!name) {
    return;
  }

  await client.POST("/api/v1/projects", {
    body: {
      name,
      description: descriptionRaw || null,
      target_framework: "react-tailwind",
    },
  });

  revalidatePath("/");
}

export async function deleteProjectAction(formData: FormData): Promise<void> {
  const client = await getAuthenticatedBackendClient();
  if (!client) {
    return;
  }

  const projectId = String(formData.get("projectId") ?? "").trim();
  if (!projectId) {
    return;
  }

  await client.DELETE("/api/v1/projects/{project_id}", {
    params: {
      path: {
        project_id: projectId,
      },
    },
  });

  revalidatePath("/");
}
