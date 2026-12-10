import { Suspense } from "react";
import { LoadingRows } from "@/components/dashboard/ui";
import { Inbox } from "@/components/messaging/inbox";

export default function AccountMessagesPage() {
  return (
    <div className="grid gap-6">
      <header>
        <h1 className="display text-4xl">Messages</h1>
        <p className="mt-1 text-sm text-muted-foreground">Conversations with the artists you buy from.</p>
      </header>
      <Suspense fallback={<LoadingRows />}>
        <Inbox basePath="/account/messages" viewer="customer" emptyHint="Use “Ask the artist” on any piece, or “Message artist” on an order." />
      </Suspense>
    </div>
  );
}
