import type { z } from "zod";
import { z as zod } from "zod";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

const errorEnvelopeSchema = zod.object({ code: zod.string(), message: zod.string() });

const validationErrorSchema = zod.object({
  detail: zod.array(zod.object({ msg: zod.string() })),
});

async function toApiError(response: Response): Promise<ApiError> {
  let code = "unknown_error";
  let message = `Request failed with status ${String(response.status)}.`;
  try {
    const body: unknown = await response.json();
    const envelope = errorEnvelopeSchema.safeParse(body);
    if (envelope.success) {
      ({ code, message } = envelope.data);
    } else {
      const validation = validationErrorSchema.safeParse(body);
      const first = validation.success ? validation.data.detail[0] : undefined;
      if (first !== undefined) {
        code = "validation_error";
        message = first.msg;
      }
    }
  } catch {
    // Non-JSON error body; keep the generic message.
  }
  return new ApiError(response.status, code, message);
}

export async function requestJson<T>(
  path: string,
  schema: z.ZodType<T>,
  init?: RequestInit,
): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, init);
  if (!response.ok) {
    throw await toApiError(response);
  }
  const body: unknown = await response.json();
  return schema.parse(body);
}

export async function requestVoid(path: string, init?: RequestInit): Promise<void> {
  const response = await fetch(`${API_BASE_URL}${path}`, init);
  if (!response.ok) {
    throw await toApiError(response);
  }
}

export function jsonInit(method: "POST" | "PUT" | "PATCH", payload: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
}
