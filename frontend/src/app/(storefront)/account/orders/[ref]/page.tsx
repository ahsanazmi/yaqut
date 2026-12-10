import { Suspense } from "react";
import { Spinner } from "@/components/dashboard/ui";
import { OrderDetail } from "@/components/commerce/order-detail";

async function Loader({ params }: { params: Promise<{ ref: string }> }) {
  const { ref } = await params;
  return <OrderDetail orderRef={decodeURIComponent(ref)} />;
}

export default function OrderPage({ params }: PageProps<"/account/orders/[ref]">) {
  return (
    <Suspense fallback={<Spinner />}>
      <Loader params={params} />
    </Suspense>
  );
}
