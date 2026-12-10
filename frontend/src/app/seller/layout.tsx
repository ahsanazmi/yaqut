import { Suspense } from "react";
import { SellerGate } from "@/components/dashboard/seller-gate";
import { FullPageSpinner } from "@/components/dashboard/full-page-spinner";

export default function SellerLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<FullPageSpinner />}>
      <SellerGate>{children}</SellerGate>
    </Suspense>
  );
}
