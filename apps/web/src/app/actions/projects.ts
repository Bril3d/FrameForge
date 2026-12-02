"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { z } from "zod";

import type { ProjectResponse } from "@frameforge/api-client";

import { getAuthenticatedBackendClient } from "@/lib/backend-api";

export type ActionResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: string };

const CreateProjectInputSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Project name is required.")
    .max(160, "Project name must be 160 characters or fewer."),
  description: z
    .string()
    .trim()
    .max(2000, "Description must be 2000 characters or fewer.")
    .optional(),
});

const ProjectIdSchema = z.string().uuid("Invalid project identifier.");

const ProjectStatusSchema = z.enum(["draft", "active", "archived"]);

export async function createProjectAction(
  _prevState: ActionResult<ProjectResponse> | null,
  formData: FormData,
): Promise<ActionResult<ProjectResponse>> {
  const client = await getAuthenticatedBackendClient();
  if (!client) {
    return {
      ok: false,
      error: "Your session expired. Sign in again to create a project.",
    };
  }

  const parsed = CreateProjectInputSchema.safeParse({
    name: formData.get("name"),
    description: formData.get("description") ?? undefined,
  });

  if (!parsed.success) {
    return {
      ok: false,
      error: parsed.error.issues[0]?.message ?? "Invalid project details.",
    };
  }

  const { data, error } = await client.POST("/api/v1/projects", {
    body: {
      name: parsed.data.name,
      description: parsed.data.description || null,
      target_framework: "react-tailwind",
    },
  });

  if (error || !data) {
    return {
      ok: false,
      error: error?.detail ?? "Failed to create project. Please try again.",
    };
  }

  revalidatePath("/");
  redirect(`/projects/${data.id}`);
}

export async function updateProjectStatusAction(
  projectId: string,
  status: string,
): Promise<ActionResult<ProjectResponse>> {
  const client = await getAuthenticatedBackendClient();
  if (!client) {
    return {
      ok: false,
      error: "Authentication required.",
    };
  }

  const parsedId = ProjectIdSchema.safeParse(projectId);
  const parsedStatus = ProjectStatusSchema.safeParse(status);
  if (!parsedId.success || !parsedStatus.success) {
    return {
      ok: false,
      error: "Invalid project status update request.",
    };
  }

  const { data, error } = await client.PATCH("/api/v1/projects/{project_id}", {
    params: { path: { project_id: parsedId.data } },
    body: { status: parsedStatus.data },
  });

  if (error || !data) {
    return {
      ok: false,
      error: error?.detail ?? "Unable to update project status.",
    };
  }

  revalidatePath("/");
  revalidatePath(`/projects/${parsedId.data}`);
  return { ok: true, data };
}

export async function deleteProjectAction(
  formData: FormData,
): Promise<ActionResult<{ deletedId: string }>> {
  const client = await getAuthenticatedBackendClient();
  if (!client) {
    return { ok: false, error: "Authentication required." };
  }

  const parsedId = ProjectIdSchema.safeParse(formData.get("projectId"));
  if (!parsedId.success) {
    return { ok: false, error: "Invalid project identifier." };
  }

  const { error } = await client.DELETE("/api/v1/projects/{project_id}", {
    params: {
      path: {
        project_id: parsedId.data,
      },
    },
  });

  if (error) {
    return {
      ok: false,
      error: error.detail ?? "Unable to delete project.",
    };
  }

  revalidatePath("/");
  return { ok: true, data: { deletedId: parsedId.data } };
}
