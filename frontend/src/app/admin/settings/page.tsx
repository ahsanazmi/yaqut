"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { errorMessage } from "@/components/dashboard/action-dialog";
import { ErrorState, LoadingRows, NativeSelect, PageHeader, Panel } from "@/components/dashboard/ui";
import { Field, FormError, SubmitButton, formValues } from "@/components/form";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import type { SettingsMap } from "@/lib/admin-types";
import { paiseToRupees, rupeesToPaise } from "@/lib/format";

type Spec = {
  key: string;
  label: string;
  kind: "rupees" | "percent" | "int" | "bool" | "text" | "email" | "select";
  optional?: boolean;
  hint?: string;
  min?: number;
  max?: number;
  options?: { value: string; label: string }[];
};

const SECTIONS: { key: string; title: string; description: string; fields: Spec[] }[] = [
  {
    key: "shipping",
    title: "Shipping",
    description: "Charged per order at checkout.",
    fields: [
      { key: "default_flat_paise", label: "Flat rate per order (₹)", kind: "rupees" },
      { key: "free_shipping_above_paise", label: "Free when the items total reaches (₹)", kind: "rupees", optional: true, hint: "Blank = never free" },
    ],
  },
  {
    key: "tax",
    title: "GST",
    description: "Prices on the shop always include GST. Enter the GSTIN only once it is registered and verified; it is printed on invoices.",
    fields: [
      { key: "gstin", label: "GSTIN", kind: "text", optional: true, max: 15, hint: "Leave blank until registered" },
    ],
  },
  {
    key: "payments",
    title: "Payments",
    description: "Online payments use Razorpay; keys are server environment variables, never stored here.",
    fields: [
      { key: "cod_enabled", label: "Offer cash on delivery", kind: "bool" },
      { key: "cod_max_order_paise", label: "Largest COD order (₹)", kind: "rupees", optional: true, hint: "Blank = no limit" },
    ],
  },
  {
    key: "orders",
    title: "Orders & returns",
    description: "Customers can request a return for this many days after delivery. Products marked as not returnable (for example personalised pieces) cannot be returned.",
    fields: [
      { key: "return_window_days", label: "Return window (days)", kind: "int", min: 0, max: 60 },
    ],
  },
  {
    key: "homepage",
    title: "Homepage",
    description: "The hero headline and introduction on the storefront.",
    fields: [
      { key: "hero_title", label: "Hero title", kind: "text", min: 2, max: 80 },
      { key: "hero_subtitle", label: "Hero subtitle", kind: "text", min: 2, max: 300 },
    ],
  },
  {
    key: "contact",
    title: "Contact",
    description: "Shown to customers in emails and on help pages.",
    fields: [
      { key: "support_email", label: "Support email", kind: "email" },
      { key: "support_phone", label: "Support phone", kind: "text", optional: true, max: 20 },
    ],
  },
];

function toInput(spec: Spec, v: unknown): string {
  if (v === null || v === undefined) return "";
  if (spec.kind === "rupees") return paiseToRupees(Number(v));
  if (spec.kind === "percent") return String(Number(v) / 100);
  return String(v);
}

function fromInput(spec: Spec, raw: string | undefined): unknown {
  if (spec.kind === "bool") return raw === "on";
  if (raw === undefined || raw.trim() === "") return spec.optional ? (spec.kind === "text" ? "" : null) : raw;
  if (spec.kind === "rupees") return rupeesToPaise(raw);
  if (spec.kind === "percent") return Math.round(Number(raw) * 100);
  if (spec.kind === "int") return Number(raw);
  return raw.trim();
}

function SettingsForm({ section, value }: { section: (typeof SECTIONS)[number]; value: Record<string, unknown> }) {
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => api(`/admin/settings/${section.key}`, { method: "PUT", body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "settings"] });
      toast.success(`${section.title} settings saved`);
    },
  });
  return (
    <Panel title={section.title} description={section.description}>
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          save.mutate(Object.fromEntries(section.fields.map((f) => [f.key, fromInput(f, v[f.key])])));
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          {section.fields.map((f) => {
            const id = `${section.key}-${f.key}`;
            if (f.kind === "bool") {
              return (
                <label key={f.key} className="flex items-center gap-2 self-end pb-2 text-sm">
                  <input type="checkbox" name={f.key} defaultChecked={!!value[f.key]} /> {f.label}
                </label>
              );
            }
            return (
              <Field key={f.key} label={f.label} name={id} hint={f.hint} className={f.kind === "text" && (f.max ?? 0) > 100 ? "sm:col-span-2" : undefined}>
                {f.kind === "select" ? (
                  <NativeSelect id={id} name={f.key} defaultValue={String(value[f.key] ?? "")}>
                    {f.options?.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </NativeSelect>
                ) : (
                  <Input
                    id={id}
                    name={f.key}
                    type={f.kind === "email" ? "email" : f.kind === "text" ? "text" : "number"}
                    step={f.kind === "rupees" || f.kind === "percent" ? "0.01" : undefined}
                    min={f.kind === "text" ? undefined : (f.min ?? 0)}
                    max={f.kind === "text" ? undefined : f.max}
                    minLength={f.kind === "text" && !f.optional ? f.min : undefined}
                    maxLength={f.kind === "text" ? f.max : undefined}
                    required={!f.optional}
                    defaultValue={toInput(f, value[f.key])}
                    className="h-10 bg-white"
                  />
                )}
              </Field>
            );
          })}
        </div>
        <FormError message={errorMessage(save.error)} />
        <div>
          <SubmitButton pending={save.isPending}>Save {section.title.toLowerCase()}</SubmitButton>
        </div>
      </form>
    </Panel>
  );
}

export default function AdminSettingsPage() {
  const q = useQuery({ queryKey: ["admin", "settings"], queryFn: () => api<SettingsMap>("/admin/settings") });
  return (
    <>
      <PageHeader title="Settings" description="Shop rules. Every change is recorded in the audit log and applies to new orders." />
      {q.isLoading ? <LoadingRows rows={6} /> : q.error || !q.data ? <ErrorState error={q.error} retry={() => q.refetch()} /> : (
        <div className="grid gap-6 xl:grid-cols-2">
          {SECTIONS.map((s) => <SettingsForm key={s.key} section={s} value={q.data[s.key] ?? {}} />)}
        </div>
      )}
    </>
  );
}
