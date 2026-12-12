"use client";

import Image from "next/image";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ImageUp, Images, Plus } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { EmptyState, ErrorState, LoadingRows, NativeSelect, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import type { Banner } from "@/lib/admin-types";
import { fmtDate } from "@/lib/format";

const local = (iso: string | null) => (iso ? new Date(new Date(iso).getTime() - new Date().getTimezoneOffset() * 60_000).toISOString().slice(0, 16) : "");
const PLACEMENTS = { home_strip: "Homepage feature band", home_hero: "Homepage hero" } as const;

export function BannersSection() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["admin", "banners"], queryFn: () => api<Banner[]>("/admin/cms/banners") });
  const [editing, setEditing] = useState<Banner | "new" | null>(null);
  const current = editing && editing !== "new" ? editing : null;
  const invalidate = () => qc.invalidateQueries({ queryKey: ["admin", "banners"] });
  const save = useMutation({
    mutationFn: async ({ body, file }: { body: Record<string, unknown>; file: File | null }) => {
      const b = current
        ? await api<Banner>(`/admin/cms/banners/${current.id}`, { method: "PUT", body })
        : await api<Banner>("/admin/cms/banners", { method: "POST", body });
      if (file) {
        const fd = new FormData();
        fd.append("file", file);
        await api(`/admin/cms/banners/${b.id}/image`, { method: "POST", body: fd });
      }
    },
    onSuccess: () => { invalidate(); toast.success("Banner saved"); setEditing(null); },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/admin/cms/banners/${id}`, { method: "DELETE" }),
    onSuccess: () => { invalidate(); toast.success("Banner deleted"); },
    onError: (e) => toast.error(e.message),
  });

  return (
    <>
      <div className="mb-4 flex items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">The first live banner in the feature band replaces the default “custom calligraphy” section on the homepage.</p>
        <Button size="sm" onClick={() => { save.reset(); setEditing("new"); }}><Plus /> New banner</Button>
      </div>
      {q.isLoading ? <LoadingRows rows={3} /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.length ? (
        <EmptyState icon={Images} title="No banners" description="The homepage shows its built-in copy until you add one." />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {q.data.map((b) => (
            <article key={b.id} className="overflow-hidden rounded-lg border bg-card">
              <div className="relative h-32 bg-gradient-to-br from-charcoal to-burgundy">
                {b.image_url && <Image src={b.image_url} alt="" fill sizes="50vw" className="object-cover" unoptimized />}
                <div className="absolute inset-0 flex flex-col justify-end bg-gradient-to-t from-black/60 to-transparent p-3 text-paper">
                  <p className="display text-xl leading-tight">{b.title}</p>
                  {b.subtitle && <p className="line-clamp-1 text-xs opacity-80">{b.subtitle}</p>}
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
                <div>
                  <p>{PLACEMENTS[b.placement]} · order {b.sort_order}</p>
                  <p className="text-xs text-muted-foreground">{b.starts_at ? fmtDate(b.starts_at) : "Now"} → {b.ends_at ? fmtDate(b.ends_at) : "no end"}</p>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge status={b.is_active ? "active" : "inactive"} />
                  <Button size="sm" variant="outline" onClick={() => { save.reset(); setEditing(b); }}>Edit</Button>
                  <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => confirm(`Delete “${b.title}”?`) && remove.mutate(b.id)}>Delete</Button>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
      <ActionDialog
        open={editing !== null}
        onOpenChange={(v) => !v && setEditing(null)}
        title={current ? "Edit banner" : "New banner"}
        wide
        pending={save.isPending}
        error={save.error}
        onSubmit={(v, el) => {
          const file = (el.elements.namedItem("image") as HTMLInputElement).files?.[0] ?? null;
          save.mutate({
            file,
            body: {
              placement: v.placement,
              title: v.title,
              subtitle: v.subtitle || null,
              link_url: v.link_url || null,
              cta_label: v.cta_label || null,
              sort_order: Number(v.sort_order || 0),
              is_active: v.is_active === "on",
              starts_at: v.starts_at ? new Date(v.starts_at).toISOString() : null,
              ends_at: v.ends_at ? new Date(v.ends_at).toISOString() : null,
            },
          });
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Placement" name="placement">
            <NativeSelect id="placement" name="placement" defaultValue={current?.placement ?? "home_strip"}>
              {Object.entries(PLACEMENTS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </NativeSelect>
          </Field>
          <Field label="Sort order" name="sort_order" hint="Lower shows first">
            <Input id="sort_order" name="sort_order" type="number" defaultValue={current?.sort_order ?? 0} className="h-10 bg-white" />
          </Field>
          <Field label="Title" name="title" className="sm:col-span-2">
            <Input id="title" name="title" required minLength={2} maxLength={120} defaultValue={current?.title} className="h-10 bg-white" />
          </Field>
          <Field label="Subtitle" name="subtitle" className="sm:col-span-2">
            <Input id="subtitle" name="subtitle" maxLength={240} defaultValue={current?.subtitle ?? ""} className="h-10 bg-white" />
          </Field>
          <Field label="Link" name="link_url" hint="A path like /c/quranic-calligraphy or a full https:// URL">
            <Input id="link_url" name="link_url" maxLength={300} defaultValue={current?.link_url ?? ""} className="h-10 bg-white" />
          </Field>
          <Field label="Button label" name="cta_label">
            <Input id="cta_label" name="cta_label" maxLength={40} defaultValue={current?.cta_label ?? ""} className="h-10 bg-white" />
          </Field>
          <Field label="Show from (optional)" name="starts_at">
            <Input id="starts_at" name="starts_at" type="datetime-local" defaultValue={local(current?.starts_at ?? null)} className="h-10 bg-white" />
          </Field>
          <Field label="Show until (optional)" name="ends_at">
            <Input id="ends_at" name="ends_at" type="datetime-local" defaultValue={local(current?.ends_at ?? null)} className="h-10 bg-white" />
          </Field>
          <Field label={current?.image_url ? "Replace image" : "Image"} name="image" hint="JPEG, PNG or WebP, wide format" className="sm:col-span-2">
            <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-dashed bg-paper p-3 text-sm text-muted-foreground">
              <ImageUp className="size-4" />
              <input id="image" name="image" type="file" accept="image/jpeg,image/png,image/webp" className="text-sm" />
            </label>
          </Field>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" name="is_active" defaultChecked={current?.is_active ?? true} /> Active
        </label>
      </ActionDialog>
    </>
  );
}
