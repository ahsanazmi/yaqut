import { PageHeader } from "@/components/dashboard/ui";
import { ProductForm } from "@/components/seller/product-form";

export default function NewProductPage() {
  return (
    <>
      <PageHeader title="New product" back={{ href: "/seller/products", label: "Products" }} />
      <ProductForm />
    </>
  );
}
