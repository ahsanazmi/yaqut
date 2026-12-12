"use client";

import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ErrorState, LoadingRows, PageHeader } from "@/components/dashboard/ui";
import { ProductForm } from "@/components/admin/product-form";
import { api } from "@/lib/api/client";
import type { Product } from "@/lib/types";

export function EditProduct() {
  const { id } = useParams<{ id: string }>();
  const q = useQuery({ queryKey: ["admin", "product", id], queryFn: () => api<Product>(`/admin/products/${id}`) });
  return (
    <>
      <PageHeader title={q.data?.title ?? "Product"} back={{ href: "/admin/products", label: "Products" }} />
      {q.isLoading ? <LoadingRows rows={8} /> : q.error ? <ErrorState error={q.error} /> : <ProductForm key={q.data!.id} product={q.data!} />}
    </>
  );
}
