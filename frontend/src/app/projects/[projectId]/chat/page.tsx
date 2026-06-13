import { ChatView } from "@/components/chat/chat-view";

export default async function ChatPage({ params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = await params;
  return <ChatView projectId={projectId} />;
}
