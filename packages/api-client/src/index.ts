/**
 * Placeholder entry point for the generated OpenAPI TypeScript client.
 *
 * Per GEMINI.md §6, OpenAPI is the backend contract and this package will hold
 * the generated TypeScript types and client from `/openapi.json` once domain
 * endpoints are introduced. Do not hand-maintain duplicate API DTOs here.
 */

export const API_PREFIX = "/api/v1" as const;

export interface HealthResponse {
  status: "ok";
  service: string;
  version: string;
  environment: string;
}

export interface ReadinessDependencyStatus {
  status: "ok" | "error";
  detail?: string | null;
}

export interface ReadinessResponse {
  status: "ready" | "degraded";
  dependencies: {
    postgres: ReadinessDependencyStatus;
    redis: ReadinessDependencyStatus;
    minio: ReadinessDependencyStatus;
  };
}
