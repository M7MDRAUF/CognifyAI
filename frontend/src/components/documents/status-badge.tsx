import { Badge } from "@/components/ui/badge";
import type { DocumentStatus } from "@/lib/types/document";

const VARIANT: Record<
  DocumentStatus,
  { variant: "secondary" | "default" | "success" | "destructive"; label: string }
> = {
  uploaded: { variant: "secondary", label: "Uploaded" },
  processing: { variant: "default", label: "Processing" },
  indexed: { variant: "success", label: "Indexed" },
  failed: { variant: "destructive", label: "Failed" },
};

export function StatusBadge({ status }: { status: DocumentStatus }) {
  const { variant, label } = VARIANT[status];
  return <Badge variant={variant}>{label}</Badge>;
}
