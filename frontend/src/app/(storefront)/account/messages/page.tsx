import { Suspense } from "react";
import { LoadingRows } from "@/components/dashboard/ui";
import { AskYaqutButton } from "@/components/messaging/ask-yaqut";
import { Inbox } from "@/components/messaging/inbox";

export default function AccountMessagesPage() {
  return (
    <div className="grid gap-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="display text-4xl">Messages</h1>
          <p className="mt-1 text-sm text-muted-foreground">Your conversations with YAQUT.</p>
        </div>
        <AskYaqutButton label="New message" variant="default" />
      </header>
      <Suspense fallback={<LoadingRows />}>
        <Inbox basePath="/account/messages" viewer="customer" emptyHint="Ask a question about any piece or order, or start a new message." />
      </Suspense>
    </div>
  );
}
