import { Suspense } from "react";
import { SellerDetail } from "./seller-detail";

export default function Page() {
  return (
    <Suspense>
      <SellerDetail />
    </Suspense>
  );
}
