export const ALLOWED_EXTENSIONS = ["pdf", "txt", "md", "docx", "csv", "xlsx"] as const;

export const MAX_FILE_SIZE_MB = 25;
export const MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024;

export type UploadValidation = { ok: true } | { ok: false; error: string };

export function validateFileForUpload(file: { name: string; size: number }): UploadValidation {
  const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (!(ALLOWED_EXTENSIONS as readonly string[]).includes(extension)) {
    return {
      ok: false,
      error: `"${file.name}" is not a supported type. Allowed: ${ALLOWED_EXTENSIONS.join(", ")}.`,
    };
  }
  if (file.size === 0) {
    return { ok: false, error: `"${file.name}" is empty.` };
  }
  if (file.size > MAX_FILE_SIZE_BYTES) {
    return {
      ok: false,
      error: `"${file.name}" exceeds the ${String(MAX_FILE_SIZE_MB)} MB limit.`,
    };
  }
  return { ok: true };
}
