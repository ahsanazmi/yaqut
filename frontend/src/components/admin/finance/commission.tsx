"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Percent, Plus } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, LoadingRows, NativeSelect } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useCategoryOptions, useSellerOptions } from "@/hooks/use-admin-options";
import { api } from "@/lib/api/client";
import type { CommissionRule, SettingsMap } from "@/lib/admin-types";
import { fmtDate } from "@/lib/format";

const pct = (bps: number) => `${(bps / 100).toLocaleString("en-IN", { maximumFractionDigits: 2 })}%`;
const toLocalInput = (iso: string | null) => (iso ? new Date(iso).toISOString().slice(0, 10) : "");

export function CommissionSection({ canManage, canSettings }: { canManage: boolean; canSettings: boolean }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["admin", "commission-rules"], queryFn: () => api<CommissionRule[]>("/admin/finance/commission-rules") });
  const settings = useQuery({ queryKey: ["admin", "settings"], queryFn: () => api<SettingsMap>("/admin/settings"), enabled: canSettings });
  const [editing, setEditing] = useState<CommissionRule | "new" | null>(null);
  const [scope, setScope] = useState<"category" | "seller">("category");
  const [target, setTarget] = useState("");
  const sellers = useSellerOptions(editing !== null && scope === "seller");
  const categories = useCategoryOptions(editing !== null && scope === "category");
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      editing && editing !== "new"
        ? api(`/admin/finance/commission-rules/${editing.id}`, { method: "PUT", body })
        : api("/admin/finance/commission-rules", { method: "POST", body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "commission-rules"] });
      toast.success("Commission rule saved");
      setEditing(null);
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/admin/finance/commission-rules/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "commission-rules"] });
      toast.success("Rule removed");
    },
    onError: (e) => toast.error(e.message),
  });
  const open = (r: CommissionRule | "new") => {
    save.reset();
    setScope(r === "new" ? "category" : r.scope);
    setTarget(r === "new" ? "" : (r.seller_id ?? r.category_id?.toString() ?? ""));
    setEditing(r);
  };
  const current = editing && editing !== "new" ? editing : null;
  const defaultBps = settings.data?.commission?.default_rate_bps as number | undefined;

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          Precedence: seller rule, then the seller&apos;s agreed rate, then category rule, then the default
          {defaultBps !== undefined && <> ({pct(defaultBps)}, set under Settings)</>}. Rates apply to orders placed after the change.
        </p>
        {canManage && <Button size="sm" onClick={() => open("new")}><Plus /> Add rule</Button>}
      </div>
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.length ? (
        <EmptyState icon={Percent} title="No commission rules" description="Every order uses the default commission rate." />
      ) : (
        <DataTable
          rows={q.data}
          rowKey={(r) => r.id}
          columns={[
            { header: "Applies to", cell: (r) => <>{r.target_name ?? "-"}<div className="text-xs text-muted-foreground">{r.scope === "seller" ? "Seller" : "Category"}</div></> },
            { header: "Rate", align: "right", cell: (r) => <span className="font-medium">{pct(r.rate_bps)}</span> },
            { header: "Effective", cell: (r) => <span className="text-muted-foreground">{r.effective_from ? fmtDate(r.effective_from) : "Always"} → {r.effective_to ? fmtDate(r.effective_to) : "open"}</span> },
            { header: "Note", cell: (r) => r.note ?? "" },
            ...(canManage
              ? [{
                  header: "",
                  align: "right" as const,
                  cell: (r: CommissionRule) => (
                    <div className="flex justify-end gap-2">
                      <Button size="sm" variant="outline" onClick={() => open(r)}>Edit</Button>
                      <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => confirm("Remove this rule?") && remove.mutate(r.id)}>Remove</Button>
                    </div>
                  ),
                }]
              : []),
          ]}
        />
      )}
      <ActionDialog
        open={editing !== null}
        onOpenChange={(v) => !v && setEditing(null)}
        title={current ? "Edit commission rule" : "New commission rule"}
        pending={save.isPending}
        error={save.error}
        onSubmit={(v) =>
          save.mutate({
            scope,
            category_id: scope === "category" ? Number(target) : null,
            seller_id: scope === "seller" ? target : null,
            rate_bps: Math.round(Number(v.rate) * 100),
            effective_from: v.effective_from ? new Date(`${v.effective_from}T00:00:00`).toISOString() : null,
            effective_to: v.effective_to ? new Date(`${v.effective_to}T00:00:00`).toISOString() : null,
            note: v.note || null,
          })
        }
      >
        <Field label="Applies to" name="scope">
          <NativeSelect id="scope" value={scope} onChange={(e) => { setScope(e.target.value as "category" | "seller"); setTarget(""); }} disabled={!!current}>
            <option value="category">A category</option>
            <option value="seller">A seller</option>
          </NativeSelect>
        </Field>
        <Field label={scope === "seller" ? "Seller" : "Category"} name="target">
          <NativeSelect id="target" required value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="" disabled>Choose…</option>
            {scope === "seller"
              ? sellers.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)
              : categories.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </NativeSelect>
        </Field>
        <Field label="Commission rate (%)" name="rate" hint="0 to 50%, up to two decimals">
          <Input id="rate" name="rate" type="number" min="0" max="50" step="0.01" required defaultValue={current ? current.rate_bps / 100 : ""} className="h-10 bg-white" />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="From (optional)" name="effective_from">
            <Input id="effective_from" name="effective_from" type="date" defaultValue={toLocalInput(current?.effective_from ?? null)} className="h-10 bg-white" />
          </Field>
          <Field label="Until (optional)" name="effective_to">
            <Input id="effective_to" name="effective_to" type="date" defaultValue={toLocalInput(current?.effective_to ?? null)} className="h-10 bg-white" />
          </Field>
        </div>
        <Field label="Internal note (optional)" name="note">
          <Input id="note" name="note" maxLength={200} defaultValue={current?.note ?? ""} className="h-10 bg-white" />
        </Field>
      </ActionDialog>
    </>
  );
}
