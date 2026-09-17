import { z } from "zod";

import { answerModelSchema } from "@/lib/types/query";

export const llmProviderSchema = z.string().min(1);
export type LlmProvider = z.infer<typeof llmProviderSchema>;

const PROVIDER_LABELS: Record<string, string> = {
  openai: "OpenAI",
  deepseek: "DeepSeek",
  nvidia: "NVIDIA NIM",
  glm: "GLM (Z.ai)",
  kimi: "Kimi (Moonshot)",
  fake: "Offline (fake provider)",
};

/** Falls back to the raw id so an unknown provider still renders. */
export function providerLabel(id: string): string {
  return PROVIDER_LABELS[id] ?? id;
}

export const unavailableReasonSchema = z
  .enum(["missing_api_key", "provider_disabled", "no_models_configured", "unknown"])
  .catch("unknown");
export type UnavailableReason = z.infer<typeof unavailableReasonSchema>;

export const llmProviderInfoSchema = z.object({
  id: llmProviderSchema,
  label: z.string(),
  available: z.boolean(),
  unavailable_reason: unavailableReasonSchema.nullish(),
  is_default: z.boolean().default(false),
});
export type LlmProviderInfo = z.infer<typeof llmProviderInfoSchema>;

export const llmModelOptionSchema = z.object({
  tier: answerModelSchema,
  model_name: z.string(),
  description: z.string(),
});
export type LlmModelOption = z.infer<typeof llmModelOptionSchema>;

/** One concrete, selectable provider+model pair. `id` is "<provider>:<model_id>". */
export const llmModelOptionEntrySchema = z.object({
  id: z.string().min(1),
  provider: llmProviderSchema,
  tier: answerModelSchema,
  model_name: z.string(),
  label: z.string(),
  description: z.string(),
  context_window_tokens: z.number().nullish(),
  available: z.boolean(),
  unavailable_reason: unavailableReasonSchema.nullish(),
});
export type LlmModelOptionEntry = z.infer<typeof llmModelOptionEntrySchema>;

export const llmConfigSchema = z.object({
  // --- v1: required, semantics unchanged ---
  provider: llmProviderSchema,
  /** False when no real external LLM API will be called (fake provider or no key). */
  configured: z.boolean(),
  default_tier: answerModelSchema,
  models: z.array(llmModelOptionSchema),
  // --- v2: defaulted, so a v1 backend response still parses ---
  contract_version: z.number().default(1),
  default_model_option_id: z.string().nullable().default(null),
  providers: z.array(llmProviderInfoSchema).default([]),
  model_options: z.array(llmModelOptionEntrySchema).default([]),
});
export type LlmConfig = z.infer<typeof llmConfigSchema>;
