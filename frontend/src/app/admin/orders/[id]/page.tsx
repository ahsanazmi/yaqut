import { Suspense } from "react";
import { AdminOrderView } from "@/components/admin/order-view";
import { LoadingRows } from "@/components/dashboard/ui";

async function Loader({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <AdminOrderView orderId={id} />;
}

export default function AdminOrderPage({ params }: PageProps<"/admin/orders/[id]">) {
  return (
    <Suspense fallback={<LoadingRows rows={6} />}>
      <Loader params={params} />
    </Suspense>
  );
}
