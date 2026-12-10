"use client";

import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { BadgePercent, Plus, Search } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, LoadingRows, NativeSelect, PageHeader, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useCategoryOptions, useSellerOptions } from "@/hooks/use-admin-options";
import { api } from "@/lib/api/client";
import type { Coupon } from "@/lib/admin-types";
import { fmtDate, money, paiseToRupees, rupeesToPaise } from "@/lib/format";
import type { Paged } from "@/lib/types";

const dt = (iso: string | null) => (iso ? new Date(new Date(iso).getTime() - new Date().getTimezoneOffset() * 60_000).toISOString().slice(0, 16) : "");
const toIso = (local: string) => (local ? new Date(local).toISOString() : null);

function describe(c: Coupon) {
  const off = c.discount_type === "percent" ? `${c.value / 100}% off` : `${money(c.value)} off`;
  const cap = c.discount_type === "percent" && c.max_discount_paise ? ` (max ${money(c.max_discount_paise)})` : "";
  const min = c.min_order_paise ? ` on ${money(c.min_order_paise)}+` : "";
  return off + cap + min;
}

function couponState(c: Coupon) {
  const now = Date.now();
  if (!c.is_active) return "inactive";
  if (c.ends_at && new Date(c.ends_at).getTime() <= now) return "expired";
  if (c.starts_at && new Date(c.starts_at).getTime() > now) return "scheduled";
  if (c.usage_limit && c.times_used >= c.usage_limit) return "used_up";
  return "live";
}

export default function AdminCouponsPage() {
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["admin", "coupons", q, page],
    queryFn: () => api<Paged<Coupon>>("/admin/coupons", { query: { q, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
  const [editing, setEditing] = useState<Coupon | "new" | null>(null);
  const blank = { owner_type: "platform", discount_type: "percent", seller_id: "", cats: [] as string[] };
  const [form, setForm] = useState(blank);
  const open = editing !== null;
  const sellers = useSellerOptions(open && form.owner_type === "seller");
  const categories = useCategoryOptions(open);
  const current = editing && editing !== "new" ? editing : null;
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      current ? api(`/admin/coupons/${current.id}`, { method: "PUT", body }) : api("/admin/coupons", { method: "POST", body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "coupons"] });
      toast.success("Coupon saved");
      setEditing(null);
    },
  });
  const toggle = useMutation({
    mutationFn: (c: Coupon) => {
      const { id, store_name, times_used, created_at, ...rest } = c;
      void store_name; void times_used; void created_at;
      return api(`/admin/coupons/${id}`, { method: "PUT", body: { ...rest, is_active: !c.is_active } });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "coupons"] }),
    onError: (e) => toast.error(e.message),
  });
  const start = (c: Coupon | "new") => {
    save.reset();
    setForm(
      c === "new"
        ? blank
        : { owner_type: c.owner_type, discount_type: c.discount_type, seller_id: c.seller_id ?? "", cats: c.category_ids?.map(String) ?? [] },
    );
    setEditing(c);
  };

  return (
    <>
      <PageHeader
        title="Coupons"
        description="Discount codes funded by the platform or by an individual seller."
        actions={<Button onClick={() => start("new")}><Plus /> New coupon</Button>}
      />
      <div className="mb-4 relative w-fit">
        <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input aria-label="Search coupons" placeholder="Code or description" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} className="h-9 w-64 bg-white pl-9" />
      </div>
      {list.isLoading ? <LoadingRows /> : list.error ? <ErrorState error={list.error} retry={() => list.refetch()} /> : !list.data?.items.length ? (
        <EmptyState icon={BadgePercent} title="No coupons yet" action={<Button onClick={() => start("new")}><Plus /> Create one</Button>} />
      ) : (
        <DataTable
          rows={list.data.items}
          rowKey={(c) => c.id}
          columns={[
            { header: "Code", cell: (c) => <><span className="font-mono font-medium">{c.code}</span>{c.description && <div className="text-xs text-muted-foreground">{c.description}</div>}</> },
            { header: "Discount", cell: (c) => describe(c) },
            { header: "Funded by", cell: (c) => (c.owner_type === "seller" ? c.store_name ?? "Seller" : "Platform") },
            { header: "Valid", cell: (c) => <span className="text-muted-foreground">{c.starts_at ? fmtDate(c.starts_at) : "Now"} → {c.ends_at ? fmtDate(c.ends_at) : "no end"}</span> },
            { header: "Used", align: "right", cell: (c) => `${c.times_used}${c.usage_limit ? ` / ${c.usage_limit}` : ""}` },
            { header: "State", cell: (c) => <StatusBadge status={couponState(c)} /> },
            {
              header: "",
              align: "right",
              cell: (c) => (
                <div className="flex justify-end gap-2">
                  <Button size="sm" variant="outline" onClick={() => start(c)}>Edit</Button>
                  <Button size="sm" variant="ghost" disabled={toggle.isPending} onClick={() => toggle.mutate(c)}>{c.is_active ? "Pause" : "Activate"}</Button>
                </div>
              ),
            },
          ]}
        />
      )}
      {list.data && <Pagination page={page} pageSize={25} total={list.data.total} onPage={setPage} />}

      <ActionDialog
        open={open}
        onOpenChange={(v) => !v && setEditing(null)}
        title={current ? `Edit ${current.code}` : "New coupon"}
        wide
        pending={save.isPending}
        error={save.error}
        onSubmit={(v) => {
          const cats = form.cats.map(Number);
          save.mutate({
            code: v.code.trim().toUpperCase(),
            description: v.description || null,
            owner_type: form.owner_type,
            seller_id: form.owner_type === "seller" ? form.seller_id : null,
            discount_type: form.discount_type,
            value: form.discount_type === "percent" ? Math.round(Number(v.value) * 100) : rupeesToPaise(v.value),
            max_discount_paise: form.discount_type === "percent" && v.max_discount ? rupeesToPaise(v.max_discount) : null,
            min_order_paise: v.min_order ? rupeesToPaise(v.min_order) : 0,
            category_ids: cats.length ? cats : null,
            usage_limit: v.usage_limit ? Number(v.usage_limit) : null,
            per_user_limit: Number(v.per_user_limit || 0),
            starts_at: toIso(v.starts_at),
            ends_at: toIso(v.ends_at),
            is_active: v.is_active === "on",
          });
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Code" name="code" hint="Letters, digits, - and _">
            <Input id="code" name="code" required minLength={3} maxLength={40} pattern="[A-Za-z0-9_\-]+" defaultValue={current?.code} className="h-10 bg-white font-mono uppercase" />
          </Field>
          <Field label="Description (shown to shoppers)" name="description">
            <Input id="description" name="description" maxLength={200} defaultValue={current?.description ?? ""} className="h-10 bg-white" />
          </Field>
          <Field label="Funded by" name="owner_type">
            <NativeSelect id="owner_type" value={form.owner_type} onChange={(e) => setForm((f) => ({ ...f, owner_type: e.target.value }))}>
              <option value="platform">Platform (reduces our commission income)</option>
              <option value="seller">A seller (reduces their earnings)</option>
            </NativeSelect>
          </Field>
          {form.owner_type === "seller" ? (
            <Field label="Seller" name="seller_id" hint="Applies only to this seller's products">
              <NativeSelect id="seller_id" required value={form.seller_id} onChange={(e) => setForm((f) => ({ ...f, seller_id: e.target.value }))}>
                <option value="" disabled>{sellers.isLoading ? "Loading…" : "Choose…"}</option>
                {sellers.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </NativeSelect>
            </Field>
          ) : <div />}
          <Field label="Discount type" name="discount_type">
            <NativeSelect id="discount_type" value={form.discount_type} onChange={(e) => setForm((f) => ({ ...f, discount_type: e.target.value }))}>
              <option value="percent">Percentage</option>
              <option value="fixed">Fixed amount</option>
            </NativeSelect>
          </Field>
          <Field label={form.discount_type === "percent" ? "Percent off" : "Amount off (₹)"} name="value">
            <Input
              id="value" name="value" type="number" required step="0.01" min="0.01" max={form.discount_type === "percent" ? 100 : undefined}
              key={form.discount_type}
              defaultValue={current && current.discount_type === form.discount_type ? (form.discount_type === "percent" ? current.value / 100 : paiseToRupees(current.value)) : ""}
              className="h-10 bg-white"
            />
          </Field>
          {form.discount_type === "percent" && (
            <Field label="Maximum discount (₹, optional)" name="max_discount">
              <Input id="max_discount" name="max_discount" type="number" step="0.01" min="1" defaultValue={paiseToRupees(current?.max_discount_paise)} className="h-10 bg-white" />
            </Field>
          )}
          <Field label="Minimum order (₹)" name="min_order">
            <Input id="min_order" name="min_order" type="number" step="0.01" min="0" defaultValue={paiseToRupees(current?.min_order_paise ?? 0)} className="h-10 bg-white" />
          </Field>
          <Field label="Total uses (blank = unlimited)" name="usage_limit">
            <Input id="usage_limit" name="usage_limit" type="number" min="1" defaultValue={current?.usage_limit ?? ""} className="h-10 bg-white" />
          </Field>
          <Field label="Uses per customer (0 = unlimited)" name="per_user_limit">
            <Input id="per_user_limit" name="per_user_limit" type="number" min="0" defaultValue={current?.per_user_limit ?? 1} className="h-10 bg-white" />
          </Field>
          <Field label="Starts (optional)" name="starts_at">
            <Input id="starts_at" name="starts_at" type="datetime-local" defaultValue={dt(current?.starts_at ?? null)} className="h-10 bg-white" />
          </Field>
          <Field label="Ends (optional)" name="ends_at">
            <Input id="ends_at" name="ends_at" type="datetime-local" defaultValue={dt(current?.ends_at ?? null)} className="h-10 bg-white" />
          </Field>
          <Field label="Limit to categories (optional)" name="category_ids" hint="Ctrl/Cmd-click to pick several; none = all" className="sm:col-span-2">
            <select
              id="category_ids"
              multiple
              value={form.cats}
              onChange={(e) => setForm((f) => ({ ...f, cats: Array.from(e.target.selectedOptions, (o) => o.value) }))}
              className="h-28 rounded-lg border border-input bg-white px-2 py-1 text-sm">
              {categories.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </Field>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" name="is_active" defaultChecked={current?.is_active ?? true} /> Active
        </label>
      </ActionDialog>
    </>
  );
}
