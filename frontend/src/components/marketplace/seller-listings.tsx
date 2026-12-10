"use client";

import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ListPlus, Tags } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, NativeSelect, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api/client";
import { fmtDateTime, money, paiseToRupees, rupeesToPaise } from "@/lib/format";
import type { Listing, MarketplaceAccount } from "@/lib/marketplace-types";
import type { Paged } from "@/lib/types";

const parseAttrs = (text: string) =>
  Object.fromEntries(
    text.split("\n").map((l) => l.split(":")).filter((p) => p.length >= 2 && p[0].trim()).map(([k, ...v]) => [k.trim(), v.join(":").trim()]),
  );
const attrsText = (a: Record<string, string>) => Object.entries(a).map(([k, v]) => `${k}: ${v}`).join("\n");

export function SellerListings({ accounts }: { accounts: MarketplaceAccount[] }) {
  const qc = useQueryClient();
  const usable = accounts.filter((a) => a.status === "connected_sandbox" || a.status === "active");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: ["seller-mkt", "listings", status, page],
    queryFn: () => api<Paged<Listing>>("/seller/marketplaces/listings", { query: { status, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });
  const accountName = (id: string) => accounts.find((a) => a.id === id)?.display_name ?? "";
  const [adding, setAdding] = useState(false);
  const [productQ, setProductQ] = useState("");
  const products = useQuery({
    queryKey: ["seller-mkt", "listable", productQ],
    queryFn: () => api<{ id: string; title: string; category: string; variant_count: number }[]>("/seller/marketplaces/listable-products", { query: { q: productQ } }),
    enabled: adding,
  });
  const [editing, setEditing] = useState<Listing | null>(null);
  const [simulating, setSimulating] = useState<Listing | null>(null);
  const invalidate = () => qc.invalidateQueries({ queryKey: ["seller-mkt"] });

  const create = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<Listing[]>("/seller/marketplaces/listings", { method: "POST", body }),
    onSuccess: (rows) => {
      invalidate();
      const failed = rows.filter((r) => r.status === "validation_failed").length;
      if (failed) toast.error(`${failed} listing(s) need fixing before they can be published. See the errors in the table.`);
      else toast.success("Queued for publishing");
      setAdding(false);
    },
  });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) => api<Listing>(`/seller/marketplaces/listings/${id}`, { method: "PUT", body }),
    onSuccess: (l) => { invalidate(); toast[l.status === "validation_failed" ? "error" : "success"](l.status === "validation_failed" ? "Saved, but it still fails validation" : "Saved and queued for publishing"); setEditing(null); },
  });
  const act = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "publish" | "delist" | "delete" }) =>
      action === "delete" ? api(`/seller/marketplaces/listings/${id}`, { method: "DELETE" }) : api(`/seller/marketplaces/listings/${id}/${action}`, { method: "POST" }),
    onSuccess: (_, v) => { invalidate(); toast.success(v.action === "delist" ? "Delisting…" : v.action === "delete" ? "Removed" : "Queued for publishing"); },
    onError: (e) => toast.error(e.message),
  });
  const simulate = useMutation({
    mutationFn: ({ listing, quantity }: { listing: Listing; quantity: number }) =>
      api<{ external_order_id: string }>(`/seller/marketplaces/accounts/${listing.account_id}/sandbox-orders`, { method: "POST", body: { listing_id: listing.id, quantity } }).then(async (r) => {
        await api(`/seller/marketplaces/accounts/${listing.account_id}/import`, { method: "POST" });
        return r;
      }),
    onSuccess: (r) => { invalidate(); toast.success(`Sandbox order ${r.external_order_id} placed and imported. See the Orders tab.`); setSimulating(null); },
  });

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <FilterTabs
          value={status}
          onChange={(v) => { setStatus(v); setPage(1); }}
          options={[{ value: "", label: "All" }, { value: "live", label: "Live" }, { value: "queued", label: "Publishing" }, { value: "validation_failed", label: "Needs fixing" }, { value: "error", label: "Errors" }, { value: "delisted", label: "Delisted" }]}
        />
        <Button size="sm" disabled={!usable.length} onClick={() => { create.reset(); setAdding(true); }}><ListPlus /> List a product</Button>
      </div>
      {!usable.length && <p className="mb-4 text-sm text-muted-foreground">Connect a marketplace account first.</p>}
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
        <EmptyState icon={Tags} title="No marketplace listings" description="Each variant of a product becomes one listing. Stock stays in sync automatically." />
      ) : (
        <DataTable
          rows={q.data.items}
          rowKey={(l) => l.id}
          columns={[
            { header: "Product", cell: (l) => <>{l.product_title}{l.variant_title && <div className="text-xs text-muted-foreground">{l.variant_title}</div>}<div className="font-mono text-xs text-muted-foreground">{l.external_sku}</div></> },
            { header: "Marketplace", cell: (l) => <>{accountName(l.account_id)}{l.external_listing_id && <div className="font-mono text-xs text-muted-foreground">{l.external_listing_id}</div>}</> },
            {
              header: "Status",
              cell: (l) => (
                <>
                  <StatusBadge status={l.status} />
                  {l.validation_errors.length > 0 && <ul className="mt-1 max-w-xs list-disc pl-4 text-xs text-destructive">{l.validation_errors.map((e) => <li key={e}>{e}</li>)}</ul>}
                  {l.last_error && !l.validation_errors.length && <div className="mt-1 max-w-xs text-xs text-destructive">{l.last_error}</div>}
                </>
              ),
            },
            { header: "Stock on marketplace", align: "right", cell: (l) => l.last_synced_qty ?? "-" },
            { header: "Price", align: "right", cell: (l) => <>{l.last_synced_price_paise ? money(l.last_synced_price_paise) : "-"}{l.price_override_paise && <div className="text-xs text-muted-foreground">override</div>}</> },
            { header: "Synced", cell: (l) => <span className="text-xs text-muted-foreground">{fmtDateTime(l.last_synced_at)}</span> },
            {
              header: "",
              align: "right",
              cell: (l) => (
                <div className="flex flex-wrap justify-end gap-1">
                  {l.status !== "delisted" && <Button size="sm" variant="outline" onClick={() => { update.reset(); setEditing(l); }}>Edit</Button>}
                  {["live", "submitted", "pending_review"].includes(l.status) && (
                    <>
                      {accounts.find((a) => a.id === l.account_id)?.environment === "sandbox" && l.status === "live" && (
                        <Button size="sm" variant="ghost" onClick={() => { simulate.reset(); setSimulating(l); }}>Test order</Button>
                      )}
                      <Button size="sm" variant="ghost" disabled={act.isPending} onClick={() => act.mutate({ id: l.id, action: "publish" })}>Sync now</Button>
                      <Button size="sm" variant="ghost" disabled={act.isPending} onClick={() => confirm("Remove this listing from the marketplace?") && act.mutate({ id: l.id, action: "delist" })}>Delist</Button>
                    </>
                  )}
                  {["draft", "validation_failed", "error", "delisted"].includes(l.status) && (
                    <>
                      <Button size="sm" variant="ghost" disabled={act.isPending} onClick={() => act.mutate({ id: l.id, action: "publish" })}>Publish</Button>
                      <Button size="sm" variant="ghost" disabled={act.isPending} onClick={() => act.mutate({ id: l.id, action: "delete" })}>Remove</Button>
                    </>
                  )}
                </div>
              ),
            },
          ]}
        />
      )}
      {q.data && <Pagination page={page} pageSize={25} total={q.data.total} onPage={setPage} />}

      <ActionDialog
        open={adding}
        onOpenChange={setAdding}
        title="List a product on a marketplace"
        description="Each active variant becomes a listing. It is validated against the marketplace's rules first."
        submitLabel="Validate & publish"
        wide
        pending={create.isPending}
        error={create.error}
        onSubmit={(v) => create.mutate({ account_id: v.account_id, product_id: v.product_id, attributes: parseAttrs(v.attributes ?? "") })}
      >
        <Field label="Marketplace account" name="account_id">
          <NativeSelect id="account_id" name="account_id" required defaultValue={usable[0]?.id}>
            {usable.map((a) => <option key={a.id} value={a.id}>{a.display_name}</option>)}
          </NativeSelect>
        </Field>
        <Field label="Find a product" name="product_q" hint="Only approved, active products can be listed">
          <Input id="product_q" value={productQ} onChange={(e) => setProductQ(e.target.value)} placeholder="Search your products" className="h-10 bg-white" />
        </Field>
        <Field label="Product" name="product_id">
          <NativeSelect id="product_id" name="product_id" required defaultValue="" key={products.data?.length}>
            <option value="" disabled>{products.isLoading ? "Loading…" : products.data?.length ? "Choose…" : "No matching products"}</option>
            {products.data?.map((p) => <option key={p.id} value={p.id}>{p.title} · {p.category} · {p.variant_count} variant(s)</option>)}
          </NativeSelect>
        </Field>
        <Field label="Extra attributes (optional)" name="attributes" hint="One per line, e.g. “frame_type: Wooden”. Validation tells you which ones a category needs.">
          <Textarea id="attributes" name="attributes" rows={3} className="bg-white font-mono text-xs" />
        </Field>
      </ActionDialog>

      <ActionDialog
        open={!!editing}
        onOpenChange={(v) => !v && setEditing(null)}
        title="Edit listing"
        description="Saving revalidates and republishes the listing."
        submitLabel="Save & republish"
        pending={update.isPending}
        error={update.error}
        onSubmit={(v) => editing && update.mutate({ id: editing.id, body: { price_override_paise: v.price ? rupeesToPaise(v.price) : null, attributes: parseAttrs(v.attributes ?? "") } })}
      >
        <Field label="Marketplace price (₹, optional)" name="price" hint="Blank = website price plus the account's markup">
          <Input id="price" name="price" type="number" min="1" step="0.01" defaultValue={paiseToRupees(editing?.price_override_paise)} className="h-10 bg-white" />
        </Field>
        <Field label="Attributes" name="attributes" hint="One per line: name: value">
          <Textarea id="attributes" name="attributes" rows={4} defaultValue={editing ? attrsText(editing.attributes) : ""} className="bg-white font-mono text-xs" />
        </Field>
      </ActionDialog>

      <ActionDialog
        open={!!simulating}
        onOpenChange={(v) => !v && setSimulating(null)}
        title="Place a sandbox test order"
        description="A simulated buyer orders this listing on the sandbox marketplace, then it is imported. Stock is reserved for real, so you can see how overselling is caught."
        submitLabel="Place test order"
        pending={simulate.isPending}
        error={simulate.error}
        onSubmit={(v) => simulating && simulate.mutate({ listing: simulating, quantity: Number(v.quantity || 1) })}
      >
        <Field label="Quantity" name="quantity">
          <Input id="quantity" name="quantity" type="number" min="1" max="20" defaultValue={1} className="h-10 bg-white" />
        </Field>
      </ActionDialog>
    </>
  );
}
