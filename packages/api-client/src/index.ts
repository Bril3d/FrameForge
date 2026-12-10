import createClient, { type ClientOptions } from "openapi-fetch";

import type { components, paths } from "./schema.d.ts";

export type { components, paths };

export const API_PREFIX = "/api/v1" as const;

export type ApiClient = ReturnType<typeof createClient<paths>>;

export type ProjectResponse = components["schemas"]["ProjectResponse"];
export type ProjectListResponse = components["schemas"]["ProjectListResponse"];
export type ProjectCreateRequest = components["schemas"]["ProjectCreate"];
export type ProjectUpdateRequest = components["schemas"]["ProjectUpdate"];
export type UploadIntentCreateRequest = components["schemas"]["UploadIntentCreate"];
export type UploadIntentResponse = components["schemas"]["UploadIntentResponse"];
export type AssetResponse = components["schemas"]["AssetResponse"];
export type AssetListResponse = components["schemas"]["AssetListResponse"];
export type DemoJobCreateRequest = components["schemas"]["DemoJobCreateRequest"];
export type JobResponse = components["schemas"]["JobResponse"];
export type JobListResponse = components["schemas"]["JobListResponse"];
export type AnalysisCreateRequest = components["schemas"]["AnalysisCreateRequest"];
export type AnalysisResponse = components["schemas"]["AnalysisResponse"];
export type AnalysisListResponse = components["schemas"]["AnalysisListResponse"];
export type AnalysisEnqueueResponse = components["schemas"]["AnalysisEnqueueResponse"];
export type GenerationResponse = components["schemas"]["GenerationResponse"];
export type GenerationListResponse = components["schemas"]["GenerationListResponse"];
export type GenerationEnqueueResponse = components["schemas"]["GenerationEnqueueResponse"];
export type BuildResponse = components["schemas"]["BuildResponse"];
export type BuildListResponse = components["schemas"]["BuildListResponse"];
export type BuildEnqueueResponse = components["schemas"]["BuildEnqueueResponse"];
export type PreviewSessionResponse = components["schemas"]["PreviewSessionResponse"];
export type ExportResponse = components["schemas"]["ExportResponse"];
export type WorkflowStartRequest = components["schemas"]["WorkflowStartRequest"];
export type WorkflowApprovalRequest = components["schemas"]["WorkflowApprovalRequest"];
export type WorkflowRunResponse = components["schemas"]["WorkflowRunResponse"];
export type WorkflowRunListResponse = components["schemas"]["WorkflowRunListResponse"];
export type EvaluationRunResponse = components["schemas"]["EvaluationRunResponse"];
export type EvaluationRunListResponse = components["schemas"]["EvaluationRunListResponse"];
export type BenchmarkSummaryResponse = components["schemas"]["BenchmarkSummaryResponse"];
export type ComparisonBenchmarkResult = components["schemas"]["ComparisonBenchmarkResult"];
export type PipelineRunSummary = components["schemas"]["PipelineRunSummary"];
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
