"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Boxes, History, Search } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, NativeSelect, PageHeader, Pagination } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import { fmtDateTime } from "@/lib/format";
import type { Paged } from "@/lib/types";

type Row = {
  variant_id: string;
  product_id: string;
  product_title: string;
  variant_title: string;
  sku: string;
  tracking_mode: "tracked" | "made_to_order" | "unlimited";
  on_hand: number;
  reserved: number;
  available: number;
  low_stock_threshold: number;
};

type Movement = {
  id: number;
  created_at: string;
  reason: string;
  delta_on_hand: number;
  delta_reserved: number;
  on_hand_after: number;
  reserved_after: number;
  reference_type: string | null;
  reference_id: string | null;
  note: string | null;
  actor: string | null;
};

type Level = "all" | "low" | "out";

const LEVELS: { value: Level; label: string }[] = [
  { value: "all", label: "All stock" },
  { value: "low", label: "Low" },
  { value: "out", label: "Out of stock" },
];

const MODE_LABEL: Record<Row["tracking_mode"], string> = {
  tracked: "Tracked",
  unlimited: "Not tracked",
  made_to_order: "Made to order",
};

export default function InventoryPage() {
  const params = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [level, setLevel] = useState<Level>((params.get("level") as Level) || "all");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Row | null>(null);
  const [history, setHistory] = useState<Row | null>(null);

  const list = useQuery({
    queryKey: ["admin", "inventory", q, level, page],
    queryFn: () => api<Paged<Row>>("/admin/inventory", { query: { q, level, page, page_size: 50 } }),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageHeader
        title="Inventory"
        description="Stock YAQUT holds, per SKU. Reserved units belong to orders that have not shipped yet. Every change is recorded with a reason."
      />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <FilterTabs value={level} options={LEVELS} onChange={(v) => { setLevel((v || "all") as Level); setPage(1); }} />
        <div className="relative">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            aria-label="Search stock"
            placeholder="Product or SKU"
            value={q}
            onChange={(e) => { setQ(e.target.value); setPage(1); }}
            className="h-9 w-64 bg-white pl-9"
          />
        </div>
      </div>
      {list.isLoading ? (
        <LoadingRows />
      ) : list.error ? (
        <ErrorState error={list.error} retry={() => list.refetch()} />
      ) : !list.data?.items.length ? (
        <EmptyState
          icon={Boxes}
          title={level === "all" ? "No stock records" : "Nothing here"}
          description={level === "all" ? "Add products to start tracking stock." : "No SKUs match this filter right now."}
        />
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border bg-card">
            <table className="w-full text-sm">
              <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-3 font-normal">Product</th>
                  <th className="px-4 py-3 font-normal">SKU</th>
                  <th className="px-4 py-3 font-normal">Mode</th>
                  <th className="px-4 py-3 text-right font-normal">On hand</th>
                  <th className="px-4 py-3 text-right font-normal">Reserved</th>
                  <th className="px-4 py-3 text-right font-normal">Available</th>
                  <th className="px-4 py-3 text-right font-normal">Reorder at</th>
                  <th className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((r) => {
                  const tracked = r.tracking_mode === "tracked";
                  const low = tracked && r.available <= r.low_stock_threshold;
                  return (
                    <tr key={r.variant_id} className="border-t">
                      <td className="px-4 py-3">
                        <Link href={`/admin/products/${r.product_id}`} className="font-medium hover:text-burgundy">{r.product_title}</Link>
                        <div className="text-xs text-muted-foreground">{r.variant_title}</div>
                      </td>
                      <td className="px-4 py-3 font-mono text-xs">{r.sku}</td>
                      <td className="px-4 py-3 text-muted-foreground">{MODE_LABEL[r.tracking_mode]}</td>
                      <td className="px-4 py-3 text-right tabular-nums">{tracked ? r.on_hand : "-"}</td>
                      <td className="px-4 py-3 text-right tabular-nums">{r.reserved}</td>
                      <td className={`px-4 py-3 text-right tabular-nums ${tracked && r.available <= 0 ? "font-medium text-destructive" : low ? "font-medium text-gold" : ""}`}>
                        {tracked ? r.available : "-"}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-muted-foreground">{tracked ? r.low_stock_threshold : "-"}</td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                          <Button size="sm" variant="ghost" onClick={() => setHistory(r)} aria-label={`Stock history for ${r.sku}`}>
                            <History />
                          </Button>
                          <Button size="sm" variant="outline" onClick={() => setEditing(r)}>Adjust</Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Pagination page={page} pageSize={50} total={list.data.total} onPage={setPage} />
        </>
      )}
      {editing && <AdjustDialog row={editing} onClose={() => setEditing(null)} />}
      {history && <HistoryDialog row={history} onClose={() => setHistory(null)} />}
    </>
  );
}

function AdjustDialog({ row, onClose }: { row: Row; onClose: () => void }) {
  const qc = useQueryClient();
  const [kind, setKind] = useState<"count" | "delta">("delta");
  const m = useMutation({
    mutationFn: (v: Record<string, string>) => {
      const body: Record<string, unknown> = { note: v.note.trim() };
      if (v.tracking_mode && v.tracking_mode !== row.tracking_mode) body.tracking_mode = v.tracking_mode;
      if (v.low_stock_threshold !== "" && Number(v.low_stock_threshold) !== row.low_stock_threshold) {
        body.low_stock_threshold = Number(v.low_stock_threshold);
      }
      if (v.qty !== "" && v.qty !== undefined) {
        if (kind === "count") body.on_hand = Number(v.qty);
        else if (Number(v.qty) !== 0) body.delta = Number(v.qty);
      }
      return api(`/admin/variants/${row.variant_id}/stock`, { method: "PATCH", body });
    },
    onSuccess: () => {
      toast.success("Stock updated");
      qc.invalidateQueries({ queryKey: ["admin", "inventory"] });
      qc.invalidateQueries({ queryKey: ["admin", "movements", row.variant_id] });
      onClose();
    },
  });
  return (
    <ActionDialog
      open
      onOpenChange={(o) => !o && onClose()}
      title={`Adjust ${row.sku}`}
      description={`${row.product_title} · ${row.variant_title}. On hand ${row.on_hand}, reserved ${row.reserved}.`}
      pending={m.isPending}
      error={m.error}
      onSubmit={(v) => m.mutate(v)}
    >
      <Field label="Change type" name="kind">
        <NativeSelect id="kind" value={kind} onChange={(e) => setKind(e.target.value as "count" | "delta")}>
          <option value="delta">Add or remove units (e.g. +5 received, -1 damaged)</option>
          <option value="count">Set counted quantity (stock take)</option>
        </NativeSelect>
      </Field>
      <Field
        label={kind === "count" ? "Counted on hand" : "Units to add (negative to remove)"}
        name="qty"
        hint={kind === "count" ? `Cannot be below the ${row.reserved} reserved for open orders.` : undefined}
      >
        <Input id="qty" name="qty" type="number" min={kind === "count" ? row.reserved : undefined} className="bg-white" />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Tracking" name="tracking_mode">
          <NativeSelect id="tracking_mode" name="tracking_mode" defaultValue={row.tracking_mode}>
            <option value="tracked">Tracked</option>
            <option value="unlimited">Not tracked</option>
            <option value="made_to_order">Made to order</option>
          </NativeSelect>
        </Field>
        <Field label="Reorder at" name="low_stock_threshold">
          <Input id="low_stock_threshold" name="low_stock_threshold" type="number" min={0} defaultValue={row.low_stock_threshold} className="bg-white" />
        </Field>
      </div>
      <Field label="Reason" name="note" hint="Required. Kept in the stock ledger.">
        <Input id="note" name="note" required minLength={3} maxLength={255} placeholder="e.g. Stock take 12 Dec, 1 frame damaged" className="bg-white" />
      </Field>
    </ActionDialog>
  );
}

function HistoryDialog({ row, onClose }: { row: Row; onClose: () => void }) {
  const q = useQuery({
    queryKey: ["admin", "movements", row.variant_id],
    queryFn: () => api<Movement[]>(`/admin/variants/${row.variant_id}/movements`),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Stock history · {row.sku}</DialogTitle>
        </DialogHeader>
        <div className="max-h-[65vh] overflow-y-auto">
          {q.isLoading ? (
            <LoadingRows rows={4} />
          ) : q.error ? (
            <ErrorState error={q.error} />
          ) : !q.data?.length ? (
            <p className="py-6 text-center text-sm text-muted-foreground">No stock movements yet.</p>
          ) : (
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-muted-foreground">
                <tr>
                  <th className="py-2 font-normal">When</th>
                  <th className="py-2 font-normal">Reason</th>
                  <th className="py-2 text-right font-normal">On hand</th>
                  <th className="py-2 text-right font-normal">Reserved</th>
                </tr>
              </thead>
              <tbody>
                {q.data.map((mv) => (
                  <tr key={mv.id} className="border-t align-top">
                    <td className="py-2 pr-3 whitespace-nowrap text-muted-foreground">{fmtDateTime(mv.created_at)}</td>
                    <td className="py-2 pr-3">
                      <span className="capitalize">{mv.reason.replaceAll("_", " ")}</span>
                      {mv.note && <div className="text-xs text-muted-foreground">{mv.note}</div>}
                      {mv.actor && <div className="text-xs text-muted-foreground">by {mv.actor}</div>}
                    </td>
                    <td className="py-2 text-right tabular-nums">
                      {mv.delta_on_hand !== 0 && <span className={mv.delta_on_hand > 0 ? "text-burgundy" : "text-destructive"}>{mv.delta_on_hand > 0 ? "+" : ""}{mv.delta_on_hand} </span>}
                      → {mv.on_hand_after}
                    </td>
                    <td className="py-2 text-right tabular-nums">
                      {mv.delta_reserved !== 0 && <span>{mv.delta_reserved > 0 ? "+" : ""}{mv.delta_reserved} </span>}
                      → {mv.reserved_after}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
