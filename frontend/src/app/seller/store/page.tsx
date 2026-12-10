"use client";

import Image from "next/image";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Upload } from "lucide-react";
import { SubmitButton, TextAreaField, TextField, formValues } from "@/components/form";
import { ErrorState, LoadingRows, PageHeader, Panel } from "@/components/dashboard/ui";
import { api, ApiError } from "@/lib/api/client";
import type { Store } from "@/lib/types";

export default function StoreSettingsPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["seller", "store"], queryFn: () => api<Store>("/seller/store") });
  const save = useMutation({
    mutationFn: (body: unknown) => api<Store>("/seller/store", { method: "PATCH", body }),
    onSuccess: (s) => {
      qc.setQueryData(["seller", "store"], s);
      toast.success("Store updated");
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Could not save"),
  });

  async function upload(kind: "logo" | "banner", file: File) {
    const fd = new FormData();
    fd.append("file", file);
    try {
      qc.setQueryData(["seller", "store"], await api<Store>(`/seller/store/${kind}`, { method: "POST", body: fd }));
      toast.success("Image updated");
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Upload failed");
    }
  }

  if (q.isLoading) return <LoadingRows />;
  if (q.error || !q.data) return <ErrorState error={q.error} />;
  const s = q.data;
  return (
    <>
      <PageHeader
        title="Store settings"
        description={<>Your public shop: <Link className="text-emerald hover:underline" href={`/artists/${s.slug}`}>/artists/{s.slug}</Link></>}
      />
      <div className="grid gap-6">
        <Panel title="Branding">
          <div className="grid gap-4 md:grid-cols-[160px_1fr]">
            {(["logo", "banner"] as const).map((kind) => {
              const url = kind === "logo" ? s.logo_url : s.banner_url;
              return (
                <label key={kind} className={`relative flex cursor-pointer items-center justify-center overflow-hidden border border-dashed bg-muted/40 text-sm text-muted-foreground hover:bg-muted ${kind === "logo" ? "aspect-square rounded-full" : "aspect-[4/1] rounded-md"}`}>
                  {url ? <Image src={url} alt={`${kind}`} fill className="object-cover" unoptimized /> : <span className="flex items-center gap-2"><Upload className="size-4" /> Upload {kind}</span>}
                  <input type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={(e) => e.target.files?.[0] && upload(kind, e.target.files[0])} />
                </label>
              );
            })}
          </div>
        </Panel>
        <Panel title="About your shop">
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate(formValues(e.currentTarget));
            }}
          >
            <div className="grid gap-4 sm:grid-cols-2">
              <TextField label="Shop name" name="name" defaultValue={s.name} required />
              <TextField label="City" name="city" defaultValue={s.city ?? ""} />
            </div>
            <TextField label="Tagline" name="tagline" defaultValue={s.tagline ?? ""} />
            <TextAreaField label="Description" name="description" rows={5} defaultValue={s.description ?? ""} />
            <TextAreaField label="Return policy" name="return_policy" rows={3} defaultValue={s.policies.returns ?? ""} />
            <TextAreaField label="Shipping policy" name="shipping_policy" rows={3} defaultValue={s.policies.shipping ?? ""} />
            <div><SubmitButton pending={save.isPending}>Save</SubmitButton></div>
          </form>
        </Panel>
      </div>
    </>
  );
}
