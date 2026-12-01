import createClient, { type ClientOptions } from "openapi-fetch";

import type { components, paths } from "./schema.d.ts";

export type { components, paths };

export const API_PREFIX = "/api/v1" as const;

export type ApiClient = ReturnType<typeof createClient<paths>>;

export type ProjectResponse = components["schemas"]["ProjectResponse"];
export type ProjectListResponse = components["schemas"]["ProjectListResponse"];
export type ProjectCreateRequest = components["schemas"]["ProjectCreate"];
export type ProjectUpdateRequest = components["schemas"]["ProjectUpdate"];
export type UserResponse = components["schemas"]["UserResponse"];
export type HealthResponse = components["schemas"]["HealthResponse"];
export type ReadinessResponse = components["schemas"]["ReadinessResponse"];
export type ErrorResponse = components["schemas"]["ErrorResponse"];

export function createFrameForgeClient(
  baseUrl: string,
  options?: Omit<ClientOptions, "baseUrl">,
): ApiClient {
  return createClient<paths>({
    baseUrl,
    ...options,
  });
}
