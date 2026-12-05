import { z } from "zod";

import type { AnalysisResponse } from "@frameforge/api-client";

export const VISION_PIPELINE_STAGES: ReadonlyArray<{
  key: string;
  label: string;
  description: string;
}> = [
  {
    key: "queued",
    label: "Queued via transactional outbox",
    description: "Analysis, Job, and OutboxEvent committed atomically in PostgreSQL.",
  },
  {
    key: "loading_normalized_asset",
    label: "Load normalized asset",
    description: "ARQ worker streams immutable EXIF-stripped PNG from MinIO.",
  },
  {
    key: "running_ocr",
    label: "Extract OCR & geometry layout",
    description: "PaddleOCR + OpenCV heuristic region detection off the API loop.",
  },
  {
    key: "completed",
    label: "Observations persisted",
    description: "Normalized JSON observations and package versions stored.",
  },
];

export const NormalizedBBoxSchema = z.object({
  x: z.number().min(0).max(1),
  y: z.number().min(0).max(1),
  w: z.number().min(0).max(1),
  h: z.number().min(0).max(1),
});

export const OCRBlockSchema = z.object({
  id: z.string(),
  text: z.string(),
  confidence: z.number().min(0).max(1),
  reading_order: z.number().int().positive(),
  bbox: NormalizedBBoxSchema,
  provenance: z.record(z.string(), z.unknown()).optional().default({}),
});

export const OCROutputSchema = z.object({
  provider: z.string(),
  model_version: z.string(),
  block_count: z.number().int().nonnegative(),
  blocks: z.array(OCRBlockSchema),
});

export const DetectedRegionSchema = z.object({
  id: z.string(),
  geometry_type: z.enum(["contour_box", "text_cluster", "horizontal_band"]),
  bbox: NormalizedBBoxSchema,
  area_ratio: z.number().min(0).max(1),
  aspect_ratio: z.number().positive(),
  confidence: z.number().min(0).max(1),
  contained_ocr_ids: z.array(z.string()).default([]),
  has_border: z.boolean(),
});

export const SemanticCandidateSchema = z.object({
  region_id: z.string(),
  candidate_role: z.string(),
  confidence: z.number().min(0).max(1),
  bbox: NormalizedBBoxSchema,
  rationale: z.string(),
  supporting_ocr_ids: z.array(z.string()).default([]),
  provenance: z.string(),
});

export const LayoutObservationsSchema = z.object({
  image_width: z.number().int().positive(),
  image_height: z.number().int().positive(),
  aspect_ratio: z.number().positive(),
  viewport_class: z.enum(["desktop", "mobile", "square"]),
  estimated_columns: z.number().int().positive(),
  primary_axis: z.enum(["vertical", "split"]),
  whitespace_ratio: z.number().min(0).max(1),
  ocr_coverage_ratio: z.number().min(0).max(1),
  semantic_interpretations: z.object({
    interpretation_method: z.string(),
    is_learned_detector: z.boolean(),
    candidates: z.array(SemanticCandidateSchema),
  }),
});

export const RuntimeVersionsSchema = z.object({
  pillow: z.string(),
  opencv: z.string(),
  paddleocr: z.string(),
  paddlepaddle: z.string(),
  ocr_provider: z.string(),
  ocr_model_version: z.string(),
  detector_provider: z.string(),
  detector_version: z.string(),
});

export interface ParsedVisionObservations {
  ocr: z.infer<typeof OCROutputSchema>;
  regions: Array<z.infer<typeof DetectedRegionSchema>>;
  layout: z.infer<typeof LayoutObservationsSchema>;
  versions: z.infer<typeof RuntimeVersionsSchema> | null;
}

export function parseVisionObservations(
  analysis: AnalysisResponse | null | undefined,
): ParsedVisionObservations | null {
  if (!analysis || analysis.status !== "completed") {
    return null;
  }

  const ocr = OCROutputSchema.safeParse(analysis.ocr_output);
  const regions = z.array(DetectedRegionSchema).safeParse(analysis.detected_regions);
  const layout = LayoutObservationsSchema.safeParse(analysis.layout_observations);
  const versions = RuntimeVersionsSchema.safeParse(analysis.runtime_versions);

  if (!ocr.success || !regions.success || !layout.success) {
    return null;
  }

  return {
    ocr: ocr.data,
    regions: regions.data,
    layout: layout.data,
    versions: versions.success ? versions.data : null,
  };
}
