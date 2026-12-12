import { Suspense } from "react";
import { EditProduct } from "./edit-product";

export default function EditProductPage() {
  return (
    <Suspense>
      <EditProduct />
    </Suspense>
  );
}
