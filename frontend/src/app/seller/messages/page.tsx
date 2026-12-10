import { Suspense } from "react";
import { LoadingRows, PageHeader } from "@/components/dashboard/ui";
import { Inbox } from "@/components/messaging/inbox";

export default function SellerMessagesPage() {
  return (
    <>
      <PageHeader title="Messages" description="Questions from buyers about your pieces and their orders. Contact details are hidden automatically; keep payments and delivery on the platform." />
      <Suspense fallback={<LoadingRows />}>
        <Inbox basePath="/seller/messages" viewer="seller" emptyHint="Buyers can message you from your product pages and their orders." />
      </Suspense>
    </>
  );
}
