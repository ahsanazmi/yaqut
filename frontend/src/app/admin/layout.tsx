import { Suspense } from "react";
import { AdminGate } from "@/components/dashboard/admin-gate";
import { FullPageSpinner } from "@/components/dashboard/full-page-spinner";

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<FullPageSpinner />}>
      <AdminGate>{children}</AdminGate>
    </Suspense>
  );
}
