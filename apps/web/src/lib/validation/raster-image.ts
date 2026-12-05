import { z } from "zod";

export const ALLOWED_RASTER_MIME_TYPES = [
  "image/png",
  "image/jpeg",
  "image/webp",
] as const;

export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024; // 10 MiB
export const MAX_IMAGE_DIMENSION = 8192;

export const DEMO_PIPELINE_STAGES: ReadonlyArray<{
  key: string;
  label: string;
  description: string;
}> = [
  {
    key: "queued",
    label: "Queued & outbox committed",
    description: "Durable Job and OutboxEvent committed atomically in PostgreSQL.",
  },
  {
    key: "queue_claimed",
    label: "ARQ worker claimed job",
    description: "Outbox dispatcher enqueued unique job ID into Redis.",
  },
  {
    key: "verifying_asset_metadata",
    label: "Verify normalized asset metadata",
    description: "Worker confirms SHA-256 checksum and immutable normalized PNG key.",
  },
  {
    key: "completed",
    label: "Lifecycle complete",
    description: "Audit event persisted; ready for Phase 5 OCR/vision modules.",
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
 * Client-side preflight validation before requesting a presigned upload URL.
 * Server-side `POST /assets/{assetId}/complete` remains authoritative and re-decodes bytes.
 */
export async function validateRasterImageFile(
  file: File,
): Promise<ImageValidationResult | ImageValidationFailure> {
  if (file.size === 0) {
    return {
      ok: false,
      code: "FILE_EMPTY",
      message:
        "Selected file is empty (0 bytes). Choose a PNG, JPEG, or WebP screenshot.",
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
      message:
        "Could not decode image bytes. The file may be corrupted or not a valid raster image.",
    };
  }
}
