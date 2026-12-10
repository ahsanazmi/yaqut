"use client";

import Image from "next/image";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ErrorState, LoadingRows, PageHeader, Panel, StatusBadge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api/client";
import { money, titleCase } from "@/lib/format";
import type { Product } from "@/lib/types";

export function ProductReview() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const q = useQuery({ queryKey: ["admin", "product", id], queryFn: () => api<Product>(`/admin/products/${id}`) });
  const act = useMutation({
    mutationFn: (action: string) => api<Product>(`/admin/products/${id}/${action}`, { method: "POST", body: { note: note || null } }),
    onSuccess: (p) => {
      qc.setQueryData(["admin", "product", id], p);
      qc.invalidateQueries({ queryKey: ["admin", "products"] });
      setNote("");
      toast.success("Updated");
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Failed"),
  });
  if (q.isLoading) return <LoadingRows rows={8} />;
  if (q.error || !q.data) return <ErrorState error={q.error} />;
  const p = q.data;
  return (
    <>
      <PageHeader title={p.title} back={{ href: "/admin/products", label: "Products" }} description={<span className="flex items-center gap-2"><StatusBadge status={p.status} /> by {p.store?.name}</span>} />
      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <div className="grid gap-6">
          <Panel title="Images">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {p.images.map((i) => (
                <div key={i.id} className="relative aspect-[4/5] overflow-hidden rounded border bg-muted">
                  <Image src={i.url} alt={i.alt_text ?? ""} fill className="object-cover" unoptimized />
                </div>
              ))}
            </div>
          </Panel>
          <Panel title="Description">
            {p.subtitle && <p className="text-arabic mb-3 text-2xl">{p.subtitle}</p>}
            <div className="prose prose-sm max-w-none" dangerouslySetInnerHTML={{ __html: p.description }} />
            <dl className="mt-4 grid gap-2 border-t pt-4 text-sm sm:grid-cols-3">
              <div><dt className="text-xs text-muted-foreground">Category</dt><dd>{p.category.name}</dd></div>
              <div><dt className="text-xs text-muted-foreground">Type</dt><dd>{titleCase(p.product_type)}</dd></div>
              <div><dt className="text-xs text-muted-foreground">Script</dt><dd>{p.script_style ? titleCase(p.script_style) : "-"}</dd></div>
            </dl>
          </Panel>
          <Panel title="Variants">
            <table className="w-full text-sm">
              <tbody>
                {p.variants.map((v) => (
                  <tr key={v.id} className="border-t first:border-0">
                    <td className="py-2">{v.title}</td>
                    <td className="py-2 font-mono text-xs">{v.sku}</td>
                    <td className="py-2">{money(v.price_paise)}</td>
                    <td className="py-2">{v.tracking_mode === "tracked" ? `${v.stock} in stock` : titleCase(v.tracking_mode)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>
        </div>
        <aside className="grid content-start gap-6">
          <Panel title="Moderation">
            <div className="grid gap-3">
              {p.moderation_note && <p className="text-sm text-muted-foreground">Last note: {p.moderation_note}</p>}
              {p.status === "pending_review" && <Button className="rounded-full" onClick={() => act.mutate("approve")}>Approve & publish</Button>}
              <Textarea placeholder="Note to the seller (required to reject)" value={note} onChange={(e) => setNote(e.target.value)} className="bg-white" />
              {["pending_review", "active", "inactive"].includes(p.status) && (
                <Button variant="outline" className="rounded-full text-destructive" disabled={!note.trim()} onClick={() => act.mutate("reject")}>Reject</Button>
              )}
              {p.status === "active" && (
                <Button variant="outline" className="rounded-full" onClick={() => act.mutate(p.is_featured ? "unfeature" : "feature")}>
                  {p.is_featured ? "Remove from featured" : "Feature on homepage"}
                </Button>
              )}
              {p.status !== "archived" && (
                <Button variant="ghost" className="text-destructive" onClick={() => confirm("Remove this listing permanently?") && act.mutate("remove")}>Remove listing</Button>
              )}
            </div>
          </Panel>
        </aside>
      </div>
    </>
  );
}
