import { z } from "zod";

export const ALLOWED_RASTER_MIME_TYPES = [
  "image/png",
  "image/jpeg",
  "image/webp",
] as const;

export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024; // 10 MiB
export const MAX_IMAGE_DIMENSION = 8192;

export const PipelineStageKeySchema = z.enum([
  "validate_asset",
  "normalize_image",
  "extract_ocr",
  "detect_regions",
  "infer_layout",
]);

export type PipelineStageKey = z.infer<typeof PipelineStageKeySchema>;

export const PIPELINE_STAGES: ReadonlyArray<{
  key: PipelineStageKey;
  label: string;
  description: string;
}> = [
  {
    key: "validate_asset",
    label: "Validate asset",
    description: "Decode raster header, verify bounds, and compute checksum.",
  },
  {
    key: "normalize_image",
    label: "Normalize image",
    description: "Strip EXIF metadata and standardize orientation/color mode.",
  },
  {
    key: "extract_ocr",
    label: "Extract OCR",
    description: "Read visible UI text spans and reading-order coordinates.",
  },
  {
    key: "detect_regions",
    label: "Detect regions",
    description: "Segment containers, navigation bars, cards, and form controls.",
  },
  {
    key: "infer_layout",
    label: "Infer layout",
    description: "Assemble spatial hierarchy ready for DesignSpec synthesis.",
  },
];

export const ValidatedImageMetaSchema = z.object({
  fileName: z.string().min(1),
  mimeType: z.enum(ALLOWED_RASTER_MIME_TYPES),
  byteSize: z.number().int().positive().max(MAX_UPLOAD_BYTES),
  width: z.number().int().positive().max(MAX_IMAGE_DIMENSION),
  height: z.number().int().positive().max(MAX_IMAGE_DIMENSION),
  previewUrl: z.string().min(1),
});

export type ValidatedImageMeta = z.infer<typeof ValidatedImageMetaSchema>;

export const MockJobStatusSchema = z.object({
  jobId: z.string().min(1),
  projectId: z.string().min(1),
  status: z.enum(["queued", "running", "completed", "failed"]),
  currentStage: PipelineStageKeySchema,
  progress: z.number().int().min(0).max(100),
  completedStages: z.array(PipelineStageKeySchema),
  errorCode: z.string().nullable(),
  errorDetail: z.string().nullable(),
  isMocked: z.literal(true),
  startedAtMs: z.number(),
});

export type MockJobStatus = z.infer<typeof MockJobStatusSchema>;

export const MockDetectedRegionSchema = z.object({
  id: z.string(),
  componentCandidate: z.enum([
    "Navbar",
    "Hero",
    "Section",
    "Container",
    "Stack",
    "Grid",
    "Card",
    "Text",
    "Button",
    "Image",
    "Input",
    "Badge",
    "Divider",
    "Footer",
  ]),
  label: z.string(),
  confidence: z.number().min(0).max(1),
  bboxNormalized: z.object({
    x: z.number().min(0).max(1),
    y: z.number().min(0).max(1),
    w: z.number().min(0).max(1),
    h: z.number().min(0).max(1),
  }),
});

export type MockDetectedRegion = z.infer<typeof MockDetectedRegionSchema>;

export const MockOcrBlockSchema = z.object({
  id: z.string(),
  readingOrder: z.number().int().positive(),
  text: z.string(),
  confidence: z.number().min(0).max(1),
  bboxNormalized: z.object({
    x: z.number().min(0).max(1),
    y: z.number().min(0).max(1),
    w: z.number().min(0).max(1),
    h: z.number().min(0).max(1),
  }),
});

export const MockAnalysisResultSchema = z.object({
  analysisId: z.string(),
  projectId: z.string(),
  assetFileName: z.string(),
  imageDimensions: z.object({
    width: z.number().int().positive(),
    height: z.number().int().positive(),
  }),
  orientation: z.enum(["desktop", "mobile", "square"]),
  visionModelVersion: z.string(),
  isMocked: z.literal(true),
  mockBoundaryNotice: z.string(),
  ocrBlocks: z.array(MockOcrBlockSchema),
  detectedRegions: z.array(MockDetectedRegionSchema),
  layoutObservations: z.object({
    gridColumnsEstimate: z.number().int().positive(),
    primaryAxis: z.enum(["vertical", "split"]),
    sectionCount: z.number().int().positive(),
  }),
});

export type MockAnalysisResult = z.infer<typeof MockAnalysisResultSchema>;

export interface ImageValidationResult {
  ok: true;
  meta: ValidatedImageMeta;
}

export interface ImageValidationFailure {
  ok: false;
  code:
    | "UNSUPPORTED_FORMAT"
    | "FILE_EMPTY"
    | "FILE_TOO_LARGE"
    | "DECODE_FAILED"
    | "DIMENSIONS_EXCEEDED";
  message: string;
}

async function decodeImageDimensions(
  file: File,
  previewUrl: string,
): Promise<{ width: number; height: number }> {
  if (typeof createImageBitmap === "function") {
    try {
      const bitmap = await createImageBitmap(file);
      const dims = { width: bitmap.width, height: bitmap.height };
      bitmap.close();
      return dims;
    } catch {
      // Fall through to HTMLImageElement decode for stricter error reporting
    }
  }

  return await new Promise<{ width: number; height: number }>(
    (resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        resolve({ width: img.naturalWidth, height: img.naturalHeight });
      };
      img.onerror = () => {
        reject(new Error("Image decode failed"));
      };
      img.src = previewUrl;
    },
  );
}

/**
 * Validate a user-selected screenshot file before preview or mocked upload.
 * Rejects SVG, animated GIF, empty files, oversized files, and undecodable bytes.
 */
export async function validateRasterImageFile(
  file: File,
): Promise<ImageValidationResult | ImageValidationFailure> {
  if (file.size === 0) {
    return {
      ok: false,
      code: "FILE_EMPTY",
      message: "Selected file is empty (0 bytes). Choose a PNG, JPEG, or WebP screenshot.",
    };
  }

  if (file.size > MAX_UPLOAD_BYTES) {
    return {
      ok: false,
      code: "FILE_TOO_LARGE",
      message: `File exceeds the 10 MiB MVP intake limit (${(file.size / (1024 * 1024)).toFixed(1)} MiB).`,
    };
  }

  const normalizedMime = file.type.toLowerCase();
  const isAllowedMime = (
    ALLOWED_RASTER_MIME_TYPES as readonly string[]
  ).includes(normalizedMime);

  if (!isAllowedMime) {
    const ext = file.name.split(".").pop()?.toLowerCase() ?? "unknown";
    return {
      ok: false,
      code: "UNSUPPORTED_FORMAT",
      message: `Unsupported format (${file.type || `.${ext}`}). FrameForge accepts raster PNG, JPEG, or WebP screenshots only; SVG and animated formats are rejected.`,
    };
  }

  const previewUrl = URL.createObjectURL(file);
  try {
    const { width, height } = await decodeImageDimensions(file, previewUrl);
    if (width <= 0 || height <= 0) {
      URL.revokeObjectURL(previewUrl);
      return {
        ok: false,
        code: "DECODE_FAILED",
        message: "Image decoded with invalid zero dimensions.",
      };
    }
    if (width > MAX_IMAGE_DIMENSION || height > MAX_IMAGE_DIMENSION) {
      URL.revokeObjectURL(previewUrl);
      return {
        ok: false,
        code: "DIMENSIONS_EXCEEDED",
        message: `Image dimensions (${width}×${height}) exceed the ${MAX_IMAGE_DIMENSION}px limit.`,
      };
    }

    const parsed = ValidatedImageMetaSchema.parse({
      fileName: file.name,
      mimeType: normalizedMime,
      byteSize: file.size,
      width,
      height,
      previewUrl,
    });
    return { ok: true, meta: parsed };
  } catch {
    URL.revokeObjectURL(previewUrl);
    return {
      ok: false,
      code: "DECODE_FAILED",
      message: "Could not decode image bytes. The file may be corrupted or not a valid raster image.",
    };
  }
}

export interface UploadAndAnalysisPort {
  startMockPipeline(options: {
    projectId: string;
    asset: ValidatedImageMeta;
    simulateFailure?: boolean;
  }): Promise<{ jobId: string; objectKey: string; simulateFailure: boolean }>;
  pollMockJob(options: {
    jobId: string;
    projectId: string;
    startedAtMs: number;
    simulateFailure: boolean;
  }): Promise<MockJobStatus>;
  buildMockAnalysis(options: {
    projectId: string;
    asset: ValidatedImageMeta;
  }): MockAnalysisResult;
}

const STAGE_ORDER: readonly PipelineStageKey[] = [
  "validate_asset",
  "normalize_image",
  "extract_ocr",
  "detect_regions",
  "infer_layout",
];

/**
 * Explicit Phase 3 mock adapter isolating unimplemented backend endpoints:
 * - POST /api/v1/assets/upload-intents (Phase 4)
 * - POST /api/v1/assets/{asset_id}/complete (Phase 4)
 * - POST /api/v1/projects/{project_id}/analyses (Phase 5)
 * - GET /api/v1/jobs/{job_id} (Phase 4)
 */
export const mockAnalysisAdapter: UploadAndAnalysisPort = {
  async startMockPipeline({ projectId, asset, simulateFailure = false }) {
    const safeFileName = asset.fileName.replace(/[^a-zA-Z0-9._-]/g, "_");
    const shortId = Math.random().toString(36).slice(2, 10);
    return {
      jobId: `mock-job-${shortId}`,
      objectKey: `uploads/${projectId}/mock-${shortId}-${safeFileName}`,
      simulateFailure,
    };
  },

  async pollMockJob({ jobId, projectId, startedAtMs, simulateFailure }) {
    const elapsedMs = Date.now() - startedAtMs;
    const stepMs = 350;
    const stepIndex = Math.floor(elapsedMs / stepMs);

    if (simulateFailure && stepIndex >= 2) {
      return MockJobStatusSchema.parse({
        jobId,
        projectId,
        status: "failed",
        currentStage: "extract_ocr",
        progress: 40,
        completedStages: ["validate_asset", "normalize_image"],
        errorCode: "MOCK_OCR_TIMEOUT",
        errorDetail:
          "Simulated analysis failure at extract_ocr. Retry or upload another screenshot.",
        isMocked: true,
        startedAtMs,
      });
    }

    if (stepIndex >= STAGE_ORDER.length) {
      return MockJobStatusSchema.parse({
        jobId,
        projectId,
        status: "completed",
        currentStage: "infer_layout",
        progress: 100,
        completedStages: [...STAGE_ORDER],
        errorCode: null,
        errorDetail: null,
        isMocked: true,
        startedAtMs,
      });
    }

    const currentStage = STAGE_ORDER[Math.max(0, stepIndex)] ?? "validate_asset";
    const completedStages = STAGE_ORDER.slice(0, Math.max(0, stepIndex));
    const progress = Math.min(95, Math.max(10, Math.round(((stepIndex + 1) / STAGE_ORDER.length) * 90)));

    return MockJobStatusSchema.parse({
      jobId,
      projectId,
      status: stepIndex === 0 ? "queued" : "running",
      currentStage,
      progress,
      completedStages,
      errorCode: null,
      errorDetail: null,
      isMocked: true,
      startedAtMs,
    });
  },

  buildMockAnalysis({ projectId, asset }) {
    const orientation =
      asset.width > asset.height
        ? "desktop"
        : asset.height > asset.width
          ? "mobile"
          : "square";
    const isDesktop = orientation === "desktop";

    return MockAnalysisResultSchema.parse({
      analysisId: `mock-analysis-${projectId.slice(0, 8)}`,
      projectId,
      assetFileName: asset.fileName,
      imageDimensions: {
        width: asset.width,
        height: asset.height,
      },
      orientation,
      visionModelVersion: "mock-heuristic-phase3-placeholder",
      isMocked: true,
      mockBoundaryNotice:
        "Mocked analysis observations generated locally in Phase 3. Real presigned MinIO upload, OpenCV normalization, PaddleOCR, and region detection will replace this adapter in Phases 4–5.",
      ocrBlocks: [
        {
          id: "ocr-1",
          readingOrder: 1,
          text: "Primary navigation & workspace header",
          confidence: 0.96,
          bboxNormalized: { x: 0.04, y: 0.03, w: 0.92, h: 0.07 },
        },
        {
          id: "ocr-2",
          readingOrder: 2,
          text: "Primary headline & value proposition",
          confidence: 0.94,
          bboxNormalized: { x: 0.08, y: 0.16, w: isDesktop ? 0.48 : 0.84, h: 0.14 },
        },
        {
          id: "ocr-3",
          readingOrder: 3,
          text: "Primary action button",
          confidence: 0.91,
          bboxNormalized: { x: 0.08, y: 0.34, w: isDesktop ? 0.18 : 0.44, h: 0.06 },
        },
      ],
      detectedRegions: [
        {
          id: "reg-1",
          componentCandidate: "Navbar",
          label: "Top navigation bar",
          confidence: 0.95,
          bboxNormalized: { x: 0.0, y: 0.0, w: 1.0, h: 0.1 },
        },
        {
          id: "reg-2",
          componentCandidate: "Hero",
          label: "Above-the-fold hero section",
          confidence: 0.92,
          bboxNormalized: { x: 0.04, y: 0.12, w: 0.92, h: 0.34 },
        },
        {
          id: "reg-3",
          componentCandidate: isDesktop ? "Grid" : "Stack",
          label: isDesktop ? "Multi-column feature grid" : "Vertical card stack",
          confidence: 0.89,
          bboxNormalized: { x: 0.04, y: 0.5, w: 0.92, h: 0.36 },
        },
        {
          id: "reg-4",
          componentCandidate: "Footer",
          label: "Page footer",
          confidence: 0.87,
          bboxNormalized: { x: 0.0, y: 0.9, w: 1.0, h: 0.1 },
        },
      ],
      layoutObservations: {
        gridColumnsEstimate: isDesktop ? 3 : 1,
        primaryAxis: isDesktop ? "split" : "vertical",
        sectionCount: 4,
      },
    });
  },
};
