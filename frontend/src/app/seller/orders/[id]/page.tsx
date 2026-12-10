import { Suspense } from "react";
import { Spinner } from "@/components/dashboard/ui";
import { SellerOrderView } from "@/components/seller/order-view";

async function Loader({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <SellerOrderView id={id} />;
}

export default function SellerOrderPage({ params }: PageProps<"/seller/orders/[id]">) {
  return (
    <Suspense fallback={<Spinner />}>
      <Loader params={params} />
    </Suspense>
  );
}
