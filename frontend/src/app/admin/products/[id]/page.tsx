import { Suspense } from "react";
import { ProductReview } from "./product-review";

export default function Page() {
  return (
    <Suspense>
      <ProductReview />
    </Suspense>
  );
}
