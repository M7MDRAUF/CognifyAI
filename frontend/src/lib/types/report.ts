import { z } from "@/lib/zod";

export const reportSchema = z.object({
  id: z.uuid(),
  query_run_id: z.uuid(),
  title: z.string(),
  markdown_content: z.string(),
  created_at: z.string(),
});

export type Report = z.infer<typeof reportSchema>;
