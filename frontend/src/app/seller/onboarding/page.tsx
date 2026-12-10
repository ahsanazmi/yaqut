"use client";

import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { CheckCircle2, Circle, FileText, Trash2, Upload } from "lucide-react";
import { Field, FormError, SubmitButton, TextAreaField, TextField, formValues } from "@/components/form";
import { NativeSelect, Panel, Spinner, StatusBadge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api/client";
import { INDIAN_STATES, type SellerApplication } from "@/lib/types";
import { titleCase } from "@/lib/format";
import { useMe } from "@/hooks/use-auth";
import { SITE } from "@/lib/site";

const DOCS = [
  { type: "pan_card", label: "PAN card", required: true },
  { type: "id_proof", label: "Identity proof (Aadhaar, passport, voter ID)", required: true },
  { type: "gst_certificate", label: "GST certificate", required: false },
  { type: "address_proof", label: "Address proof", required: false },
  { type: "cancelled_cheque", label: "Cancelled cheque", required: false },
];

export default function SellerOnboardingPage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const app = useQuery({
    queryKey: ["seller", "application"],
    queryFn: async () => {
      try {
        return await api<SellerApplication>("/seller/application");
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });
  const setApp = (a: SellerApplication) => qc.setQueryData(["seller", "application"], a);
  const data = app.data;
  const editable = !data || data.status === "draft" || data.status === "rejected";

  const submit = useMutation({
    mutationFn: () => api<SellerApplication>("/seller/application/submit", { method: "POST" }),
    onSuccess: (a) => {
      setApp(a);
      toast.success("Application submitted. We'll review it shortly.");
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Could not submit"),
  });

  if (app.isLoading || !me) return <div className="flex min-h-screen items-center justify-center"><Spinner /></div>;

  return (
    <div className="mx-auto max-w-3xl px-4 py-10">
      <Link href="/" className="display text-2xl tracking-[0.2em]">{SITE.name.toUpperCase()}</Link>
      <div className="mt-8 mb-8 space-y-2">
        <p className="eyebrow">Seller centre</p>
        <h1 className="display text-4xl md:text-5xl">Open your calligraphy shop</h1>
        <p className="text-muted-foreground">
          Tell us about you and your work. Once approved, you can list products and receive orders.
        </p>
      </div>

      {!me.email_verified && (
        <div className="mb-6 rounded-lg border border-gold/40 bg-gold/10 p-4 text-sm">
          Please verify your email address before applying. Check your inbox for the verification link.
        </div>
      )}

      {data && data.status !== "draft" && (
        <Panel className="mb-6">
          <div className="flex flex-wrap items-center gap-3">
            <StatusBadge status={data.status} />
            {data.status === "submitted" && <span className="text-sm">Your application is under review. We&apos;ll notify you by email.</span>}
            {data.status === "rejected" && (
              <span className="text-sm text-destructive">Changes requested: {data.rejection_reason}</span>
            )}
            {data.status === "suspended" && <span className="text-sm text-destructive">{data.rejection_reason}</span>}
          </div>
        </Panel>
      )}

      <div className="grid gap-6">
        <ApplicationForm data={data ?? null} editable={editable && !!me.email_verified} onSaved={setApp} />
        {data && <Documents data={data} editable={data.status !== "approved" && data.status !== "suspended"} onSaved={setApp} />}
        {data && <PayoutForm data={data} editable={editable} onSaved={setApp} />}
        {data && editable && (
          <Panel title="Submit for review">
            <ul className="mb-4 grid gap-1 text-sm">
              {[
                ["Shop & business details", true],
                ["PAN card uploaded", !data.missing_requirements.includes("document:pan_card")],
                ["Identity proof uploaded", !data.missing_requirements.includes("document:id_proof")],
                ["Bank account added", !data.missing_requirements.includes("payout_account")],
              ].map(([label, ok]) => (
                <li key={String(label)} className="flex items-center gap-2">
                  {ok ? <CheckCircle2 className="size-4 text-emerald" /> : <Circle className="size-4 text-muted-foreground" />}
                  {label}
                </li>
              ))}
            </ul>
            <Button
              className="rounded-full"
              disabled={data.missing_requirements.length > 0 || submit.isPending}
              onClick={() => submit.mutate()}
            >
              Submit application
            </Button>
          </Panel>
        )}
      </div>
    </div>
  );
}

function ApplicationForm({
  data,
  editable,
  onSaved,
}: {
  data: SellerApplication | null;
  editable: boolean;
  onSaved: (a: SellerApplication) => void;
}) {
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (body: unknown) => api<SellerApplication>("/seller/application", { method: "PUT", body }),
    onSuccess: (a) => {
      onSaved(a);
      setErrors({});
      setError(null);
      toast.success("Details saved");
    },
    onError: (e) => {
      if (e instanceof ApiError) {
        setErrors(e.fieldErrors());
        setError(e.message);
      }
    },
  });

  function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    save.mutate({
      shop_name: v.shop_name,
      shop_slug: v.shop_slug || null,
      tagline: v.tagline || null,
      description: v.description || null,
      legal_name: v.legal_name,
      business_type: v.business_type,
      contact_phone: v.contact_phone,
      pan: v.pan,
      gstin: v.gstin || null,
      address: { line1: v.line1, line2: v.line2 || null, city: v.city, state: v.state, postal_code: v.postal_code },
    });
  }

  const a = data?.address ?? {};
  return (
    <Panel title="1. Shop & business details" description="Your PAN is encrypted and only the last 4 digits are shown.">
      <form onSubmit={onSubmit} className="grid gap-4">
        <FormError message={error} />
        <fieldset disabled={!editable} className="grid gap-4 disabled:opacity-80">
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label="Shop name" name="shop_name" defaultValue={data?.store?.name} required error={errors.shop_name} />
            <TextField label="Shop URL" name="shop_slug" defaultValue={data?.store?.slug} placeholder="noor-calligraphy" hint="Letters, numbers and hyphens" error={errors.shop_slug} />
          </div>
          <TextField label="Tagline" name="tagline" defaultValue={data?.store?.tagline ?? ""} error={errors.tagline} />
          <TextAreaField label="About your work" name="description" rows={4} defaultValue={data?.store?.description ?? ""} error={errors.description} />
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField label="Legal / owner name" name="legal_name" defaultValue={data?.legal_name} required error={errors.legal_name} />
            <Field label="Business type" name="business_type">
              <NativeSelect id="business_type" name="business_type" defaultValue={data?.business_type ?? "individual"}>
                {["individual", "proprietorship", "partnership", "llp", "company"].map((t) => (
                  <option key={t} value={t}>{titleCase(t)}</option>
                ))}
              </NativeSelect>
            </Field>
            <TextField label="Phone" name="contact_phone" type="tel" defaultValue={data?.contact_phone} required error={errors.contact_phone} />
            <TextField
              label="PAN"
              name="pan"
              required
              placeholder={data?.pan_last4 ? `••••••${data.pan_last4}` : "ABCDE1234F"}
              hint={data?.pan_last4 ? "Re-enter your PAN to save changes" : undefined}
              error={errors.pan}
              className="uppercase"
            />
            <TextField label="GSTIN (if registered)" name="gstin" defaultValue={data?.gstin ?? ""} error={errors.gstin} />
          </div>
          <p className="eyebrow pt-2">Pickup / business address</p>
          <TextField label="Address line 1" name="line1" defaultValue={a.line1} required error={errors.line1} />
          <TextField label="Address line 2" name="line2" defaultValue={a.line2 ?? ""} />
          <div className="grid gap-4 sm:grid-cols-3">
            <TextField label="City" name="city" defaultValue={a.city} required error={errors.city} />
            <Field label="State" name="state">
              <NativeSelect id="state" name="state" defaultValue={a.state ?? ""} required>
                <option value="" disabled>Select state</option>
                {INDIAN_STATES.map((s) => <option key={s}>{s}</option>)}
              </NativeSelect>
            </Field>
            <TextField label="PIN code" name="postal_code" inputMode="numeric" defaultValue={a.postal_code} required error={errors.postal_code} />
          </div>
        </fieldset>
        {editable && (
          <div>
            <SubmitButton pending={save.isPending}>Save details</SubmitButton>
          </div>
        )}
      </form>
    </Panel>
  );
}

function Documents({ data, editable, onSaved }: { data: SellerApplication; editable: boolean; onSaved: (a: SellerApplication) => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  async function upload(docType: string, file: File) {
    setBusy(docType);
    const fd = new FormData();
    fd.append("doc_type", docType);
    fd.append("file", file);
    try {
      onSaved(await api<SellerApplication>("/seller/documents", { method: "POST", body: fd }));
      toast.success("Document uploaded");
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Upload failed");
    } finally {
      setBusy(null);
    }
  }
  async function remove(id: string) {
    try {
      onSaved(await api<SellerApplication>(`/seller/documents/${id}`, { method: "DELETE" }));
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Could not delete");
    }
  }
  return (
    <Panel title="2. Verification documents" description="PDF, JPG or PNG up to 10 MB. Stored privately and seen only by our verification team.">
      <ul className="divide-y">
        {DOCS.map((d) => {
          const docs = data.documents.filter((x) => x.doc_type === d.type);
          return (
            <li key={d.type} className="flex flex-wrap items-center gap-3 py-3">
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium">
                  {d.label} {d.required && <span className="text-destructive">*</span>}
                </p>
                {docs.map((doc) => (
                  <div key={doc.id} className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                    <FileText className="size-3.5" /> {doc.original_name ?? "document"} <StatusBadge status={doc.status} />
                    {doc.review_note && <span className="text-destructive">{doc.review_note}</span>}
                    {editable && doc.status !== "verified" && (
                      <button onClick={() => remove(doc.id)} aria-label="Remove document" className="hover:text-destructive">
                        <Trash2 className="size-3.5" />
                      </button>
                    )}
                  </div>
                ))}
              </div>
              {editable && (
                <label className="inline-flex cursor-pointer items-center gap-2 rounded-full border px-3 py-1.5 text-sm hover:bg-muted">
                  {busy === d.type ? <Spinner className="size-4" /> : <Upload className="size-4" />}
                  Upload
                  <input
                    type="file"
                    className="sr-only"
                    accept="application/pdf,image/jpeg,image/png,image/webp"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) upload(d.type, f);
                      e.target.value = "";
                    }}
                  />
                </label>
              )}
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

function PayoutForm({ data, editable, onSaved }: { data: SellerApplication; editable: boolean; onSaved: (a: SellerApplication) => void }) {
  const [errors, setErrors] = useState<Record<string, string>>({});
  const save = useMutation({
    mutationFn: (body: unknown) => api<SellerApplication>("/seller/payout-account", { method: "PUT", body }),
    onSuccess: (a) => {
      onSaved(a);
      setErrors({});
      toast.success("Bank account saved");
    },
    onError: (e) => e instanceof ApiError && setErrors(e.fieldErrors()),
  });
  const acct = data.payout_account;
  return (
    <Panel title="3. Payout bank account" description="Earnings are paid to this account. The account number is encrypted.">
      {acct && (
        <p className="mb-4 text-sm">
          Current: <strong>{acct.account_holder}</strong> · ••••{acct.account_last4} · {acct.ifsc}
        </p>
      )}
      <form
        className="grid gap-4 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          const v = formValues(e.currentTarget);
          save.mutate({ ...v, bank_name: v.bank_name || null, upi_id: v.upi_id || null });
        }}
      >
        <fieldset disabled={!editable} className="contents">
          <TextField label="Account holder name" name="account_holder" defaultValue={acct?.account_holder} required error={errors.account_holder} />
          <TextField label="Account number" name="account_number" inputMode="numeric" required error={errors.account_number} />
          <TextField label="IFSC" name="ifsc" defaultValue={acct?.ifsc} required error={errors.ifsc} />
          <TextField label="Bank name" name="bank_name" defaultValue={acct?.bank_name ?? ""} />
          <TextField label="UPI ID (optional)" name="upi_id" defaultValue={acct?.upi_id ?? ""} />
        </fieldset>
        {editable && (
          <div className="sm:col-span-2">
            <SubmitButton pending={save.isPending}>{acct ? "Update bank account" : "Save bank account"}</SubmitButton>
          </div>
        )}
      </form>
    </Panel>
  );
}
