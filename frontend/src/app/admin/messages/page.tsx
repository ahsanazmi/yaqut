import { Suspense } from "react";
import { LoadingRows, PageHeader } from "@/components/dashboard/ui";
import { Inbox } from "@/components/messaging/inbox";

export default function AdminMessagesPage() {
  return (
    <>
      <PageHeader title="Messages" description="Read-only view of buyer–artist conversations, for dispute support." />
      <Suspense fallback={<LoadingRows />}>
        <Inbox basePath="/admin/messages" viewer="admin" emptyHint="No conversations yet." />
      </Suspense>
    </>
  );
}
