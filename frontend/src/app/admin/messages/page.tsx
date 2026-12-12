import { Suspense } from "react";
import { LoadingRows, PageHeader } from "@/components/dashboard/ui";
import { Inbox } from "@/components/messaging/inbox";

export default function AdminMessagesPage() {
  return (
    <>
      <PageHeader title="Messages" description="Customer questions. Replies are sent as YAQUT." />
      <Suspense fallback={<LoadingRows />}>
        <Inbox basePath="/admin/messages" viewer="staff" emptyHint="No customer messages yet." />
      </Suspense>
    </>
  );
}
