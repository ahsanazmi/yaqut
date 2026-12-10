import { Suspense } from "react";
import { AdminCustomerView } from "@/components/admin/customer-view";
import { LoadingRows } from "@/components/dashboard/ui";

async function Loader({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <AdminCustomerView userId={id} />;
}

export default function AdminCustomerPage({ params }: PageProps<"/admin/customers/[id]">) {
  return (
    <Suspense fallback={<LoadingRows rows={5} />}>
      <Loader params={params} />
    </Suspense>
  );
}
