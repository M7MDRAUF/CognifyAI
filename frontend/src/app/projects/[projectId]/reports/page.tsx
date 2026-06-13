import { ReportsView } from "@/components/reports/reports-view";

export default async function ReportsPage({ params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = await params;
  return <ReportsView projectId={projectId} />;
}
