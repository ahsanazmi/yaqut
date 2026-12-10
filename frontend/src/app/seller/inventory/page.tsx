"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Boxes } from "lucide-react";
import { EmptyState, ErrorState, LoadingRows, PageHeader } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api/client";

type Row = {
  variant_id: string;
  product_id: string;
  product_title: string;
  variant_title: string;
  sku: string;
  on_hand: number;
  reserved: number;
  available: number;
  low_stock_threshold: number;
};

export default function InventoryPage() {
  const q = useQuery({ queryKey: ["seller", "low-stock"], queryFn: () => api<Row[]>("/seller/inventory/low-stock") });
  return (
    <>
      <PageHeader
        title="Inventory"
        description="Variants at or below their low-stock threshold. Stock is shared across your website and connected marketplaces."
      />
      {q.isLoading ? (
        <LoadingRows />
      ) : q.error ? (
        <ErrorState error={q.error} />
      ) : !q.data?.length ? (
        <EmptyState icon={Boxes} title="Stock levels look healthy" description="Nothing is running low right now." />
      ) : (
        <div className="overflow-x-auto rounded-lg border bg-card">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-3 font-normal">Product</th>
                <th className="px-4 py-3 font-normal">SKU</th>
                <th className="px-4 py-3 font-normal">On hand</th>
                <th className="px-4 py-3 font-normal">Reserved</th>
                <th className="px-4 py-3 font-normal">Available</th>
                <th className="px-4 py-3 font-normal">Set stock</th>
              </tr>
            </thead>
            <tbody>{q.data.map((r) => <StockRow key={r.variant_id} row={r} />)}</tbody>
          </table>
        </div>
      )}
    </>
  );
}

function StockRow({ row }: { row: Row }) {
  const qc = useQueryClient();
  const [value, setValue] = useState(String(row.on_hand));
  const m = useMutation({
    mutationFn: () => api(`/seller/variants/${row.variant_id}/stock`, { method: "PATCH", body: { on_hand: Number(value) } }),
    onSuccess: () => {
      toast.success("Stock updated");
      qc.invalidateQueries({ queryKey: ["seller", "low-stock"] });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Update failed"),
  });
  return (
    <tr className="border-t">
      <td className="px-4 py-3">
        <Link href={`/seller/products/${row.product_id}`} className="font-medium hover:underline">{row.product_title}</Link>
        <div className="text-xs text-muted-foreground">{row.variant_title}</div>
      </td>
      <td className="px-4 py-3 font-mono text-xs">{row.sku}</td>
      <td className="px-4 py-3">{row.on_hand}</td>
      <td className="px-4 py-3">{row.reserved}</td>
      <td className={row.available <= 0 ? "px-4 py-3 font-medium text-destructive" : "px-4 py-3"}>{row.available}</td>
      <td className="px-4 py-3">
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
          <Input type="number" min={row.reserved} value={value} onChange={(e) => setValue(e.target.value)} className="h-8 w-20 bg-white" aria-label="New stock" />
          <Button size="sm" disabled={m.isPending}>Save</Button>
        </form>
      </td>
    </tr>
  );
}
