import type { z } from "zod";
import { z as zod } from "zod";

import {
  type ApiErrorKind,
  type ErrorFacts,
  type ValidationFacts,
  userFacingMessage,
} from "@/lib/api/error-messages";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

interface ApiErrorDetails {
  kind?: ApiErrorKind;
  correlationId?: string | null;
  serverMessage?: string | null;
  validation?: ValidationFacts | null;
}

/**
 * Every failure the API client raises. `message` is the user-facing sentence
 * (`error-messages.ts`); `code`, `status` and `correlationId` stay machine-readable for the few
 * views that branch on them, and `serverMessage` keeps the backend's own text for diagnosis.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  /** `network`: no readable response (offline, or a cross-origin 500 without CORS, FE-014). */
  readonly kind: ApiErrorKind;
  readonly correlationId: string | null;
  readonly serverMessage: string | null;
  readonly validation: ValidationFacts | null;

  constructor(status: number, code: string, message: string, details: ApiErrorDetails = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.kind = details.kind ?? "http";
    this.correlationId = details.correlationId ?? null;
    this.serverMessage = details.serverMessage ?? null;
    this.validation = details.validation ?? null;
  }

  static fromFacts(facts: ErrorFacts): ApiError {
    return new ApiError(facts.status, facts.code, userFacingMessage(facts), facts);
  }
}

const errorEnvelopeSchema = zod.object({
  code: zod.string(),
  message: zod.string(),
  correlation_id: zod.string().nullish(),
});

const validationErrorSchema = zod.object({
  detail: zod.array(
    zod.object({
      msg: zod.string(),
      type: zod.string().optional(),
      loc: zod.array(zod.union([zod.string(), zod.number()])).optional(),
      ctx: zod.record(zod.string(), zod.unknown()).nullish(),
    }),
  ),
});

async function toApiError(response: Response): Promise<ApiError> {
  const facts: ErrorFacts = {
    status: response.status,
    code: "unknown_error",
    kind: "http",
    serverMessage: null,
    correlationId: response.headers.get("X-Correlation-ID"),
    validation: null,
  };
  try {
    const body: unknown = await response.json();
    const envelope = errorEnvelopeSchema.safeParse(body);
    if (envelope.success) {
      facts.code = envelope.data.code;
      facts.serverMessage = envelope.data.message;
      facts.correlationId = envelope.data.correlation_id ?? facts.correlationId;
    } else {
      const validation = validationErrorSchema.safeParse(body);
      const first = validation.success ? validation.data.detail[0] : undefined;
      if (first !== undefined) {
        facts.code = "validation_error";
        facts.serverMessage = first.msg;
        facts.validation = {
          type: first.type ?? "unknown",
          loc: first.loc ?? [],
          ctx: first.ctx ?? null,
        };
      }
    }
  } catch {
    // Non-JSON error body; the generic wording for the status applies.
  }
  return ApiError.fromFacts(facts);
}

/**
 * `fetch` rejects with a `TypeError` when no response is readable: the server is down, the
 * network is gone, or a cross-origin response lacks CORS headers (the backend's unexpected 500s,
 * FE-014 / OD-05). An abort is the caller's own decision and is rethrown untouched.
 */
async function send(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API_BASE_URL}${path}`, init);
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") {
      throw cause;
    }
    throw ApiError.fromFacts({
      status: 0,
      code: "network_error",
      kind: "network",
      serverMessage: cause instanceof Error ? cause.message : null,
      correlationId: null,
      validation: null,
    });
  }
}

export async function requestJson<T>(
  path: string,
  schema: z.ZodType<T>,
  init?: RequestInit,
): Promise<T> {
  const response = await send(path, init);
  if (!response.ok) {
    throw await toApiError(response);
  }
  const body: unknown = await response.json();
  const parsed = schema.safeParse(body);
  if (!parsed.success) {
    throw ApiError.fromFacts({
      status: response.status,
      code: "invalid_response",
      kind: "http",
      serverMessage: parsed.error.message,
      correlationId: response.headers.get("X-Correlation-ID"),
      validation: null,
    });
  }
  return parsed.data;
}

export async function requestVoid(path: string, init?: RequestInit): Promise<void> {
  const response = await send(path, init);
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
