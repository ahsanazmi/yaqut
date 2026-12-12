"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ExternalLink, FileText, Plus } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, LoadingRows, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api/client";
import type { CmsPage } from "@/lib/admin-types";
import { fmtDateTime } from "@/lib/format";

export function PagesSection() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["admin", "cms-pages"], queryFn: () => api<CmsPage[]>("/admin/cms/pages") });
  const [editingId, setEditingId] = useState<string | "new" | null>(null);
  const full = useQuery({
    queryKey: ["admin", "cms-page", editingId],
    queryFn: () => api<CmsPage>(`/admin/cms/pages/${editingId}`),
    enabled: !!editingId && editingId !== "new",
  });
  const current = editingId && editingId !== "new" ? full.data : null;
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      editingId && editingId !== "new" ? api(`/admin/cms/pages/${editingId}`, { method: "PUT", body }) : api("/admin/cms/pages", { method: "POST", body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "cms-pages"] });
      qc.invalidateQueries({ queryKey: ["admin", "cms-page"] });
      toast.success("Page saved");
      setEditingId(null);
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/admin/cms/pages/${id}`, { method: "DELETE" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["admin", "cms-pages"] }); toast.success("Page deleted"); },
    onError: (e) => toast.error(e.message),
  });
  const ready = editingId === "new" || !!full.data;

  return (
    <>
      <div className="mb-4 flex items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">Published pages appear in the site footer at /pages/&lt;address&gt;. Shipping, privacy and terms pages are expected.</p>
        <Button size="sm" onClick={() => { save.reset(); setEditingId("new"); }}><Plus /> New page</Button>
      </div>
      {q.isLoading ? <LoadingRows rows={3} /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.length ? (
        <EmptyState icon={FileText} title="No pages yet" description="Start with Shipping & returns (address: shipping-returns), Privacy policy (privacy) and Terms (terms)." />
      ) : (
        <DataTable
          rows={q.data}
          rowKey={(p) => p.id}
          columns={[
            { header: "Title", cell: (p) => <span className="font-medium">{p.title}</span> },
            { header: "Address", cell: (p) => <span className="font-mono text-xs">/pages/{p.slug}</span> },
            { header: "Status", cell: (p) => <StatusBadge status={p.is_published ? "published" : "draft"} /> },
            { header: "Updated", cell: (p) => <span className="text-muted-foreground">{fmtDateTime(p.updated_at)}</span> },
            {
              header: "",
              align: "right",
              cell: (p) => (
                <div className="flex justify-end gap-2">
                  {p.is_published && (
                    <Link href={`/pages/${p.slug}`} target="_blank" className={buttonVariants({ size: "sm", variant: "ghost" })}>
                      <ExternalLink /> View
                    </Link>
                  )}
                  <Button size="sm" variant="outline" onClick={() => { save.reset(); setEditingId(p.id); }}>Edit</Button>
                  <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => confirm(`Delete “${p.title}”?`) && remove.mutate(p.id)}>Delete</Button>
                </div>
              ),
            },
          ]}
        />
      )}
      <ActionDialog
        open={editingId !== null}
        onOpenChange={(v) => !v && setEditingId(null)}
        title={editingId === "new" ? "New page" : `Edit ${current?.title ?? "page"}`}
        wide
        pending={save.isPending}
        error={save.error ?? full.error}
        onSubmit={(v) =>
          save.mutate({
            title: v.title,
            slug: v.slug.trim().toLowerCase(),
            body_html: v.body_html,
            seo_description: v.seo_description || null,
            is_published: v.is_published === "on",
          })
        }
      >
        {!ready ? <LoadingRows rows={3} /> : (
          <div key={current?.id ?? "new"} className="grid gap-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Title" name="title">
                <Input id="title" name="title" required minLength={2} maxLength={160} defaultValue={current?.title} className="h-10 bg-white" />
              </Field>
              <Field label="Address" name="slug" hint="Lowercase letters, digits and hyphens">
                <Input id="slug" name="slug" required minLength={2} maxLength={80} pattern="[a-z0-9]+(-[a-z0-9]+)*" defaultValue={current?.slug} className="h-10 bg-white font-mono" />
              </Field>
            </div>
            <Field label="Search description (optional)" name="seo_description">
              <Input id="seo_description" name="seo_description" maxLength={300} defaultValue={current?.seo_description ?? ""} className="h-10 bg-white" />
            </Field>
            <Field label="Content (HTML)" name="body_html" hint="Headings, paragraphs, lists, links, bold/italic and tables are kept; scripts, styles and other tags are removed when saved.">
              <Textarea id="body_html" name="body_html" rows={14} maxLength={100_000} defaultValue={current?.body_html ?? ""} className="bg-white font-mono text-xs" placeholder="<h2>Shipping</h2>\n<p>Every piece is packed at our Aligarh studio…</p>" />
            </Field>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" name="is_published" defaultChecked={current?.is_published ?? false} /> Published
            </label>
          </div>
        )}
      </ActionDialog>
    </>
  );
}
