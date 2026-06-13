import { DocumentsView } from "@/components/documents/documents-view";

export default async function DocumentsPage({
  params,
}: {
  params: Promise<{ projectId: string }>;
}) {
  const { projectId } = await params;
  return (
    <div className="space-y-4">
      <h2 className="text-2xl font-semibold tracking-tight">Documents</h2>
      <DocumentsView projectId={projectId} />
    </div>
  );
}
