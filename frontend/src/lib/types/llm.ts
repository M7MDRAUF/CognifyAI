import { z } from "zod";

import { answerModelSchema } from "@/lib/types/query";

export const llmProviderSchema = z.enum(["openai", "fake"]);
export type LlmProvider = z.infer<typeof llmProviderSchema>;

export const llmModelOptionSchema = z.object({
  tier: answerModelSchema,
  model_name: z.string(),
  description: z.string(),
});
export type LlmModelOption = z.infer<typeof llmModelOptionSchema>;

export const llmConfigSchema = z.object({
  provider: llmProviderSchema,
  /** False when no real external LLM API will be called (fake provider or no key). */
  configured: z.boolean(),
  default_tier: answerModelSchema,
  models: z.array(llmModelOptionSchema),
});
export type LlmConfig = z.infer<typeof llmConfigSchema>;
