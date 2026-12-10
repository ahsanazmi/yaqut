"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { FormError, SubmitButton, TextAreaField, TextField, formValues } from "@/components/form";
import { ErrorState, LoadingRows, PageHeader, Panel, StatusBadge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { api, ApiError } from "@/lib/api/client";
import type { Category } from "@/lib/types";

export default function AdminCategoriesPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["admin", "categories"], queryFn: () => api<Category[]>("/admin/categories") });
  const [editing, setEditing] = useState<Category | "new" | null>(null);
  const del = useMutation({
    mutationFn: (id: number) => api(`/admin/categories/${id}`, { method: "DELETE" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["admin", "categories"] }); toast.success("Category deleted"); },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Failed"),
  });
  return (
    <>
      <PageHeader title="Categories" actions={<Button className="rounded-full" onClick={() => setEditing("new")}><Plus /> New category</Button>} />
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} /> : (
        <Panel>
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted-foreground">
              <tr><th className="pb-2 font-normal">Name</th><th className="pb-2 font-normal">Slug</th><th className="pb-2 font-normal">Products</th><th className="pb-2 font-normal">Status</th><th /></tr>
            </thead>
            <tbody>
              {q.data!.map((c) => (
                <tr key={c.id} className="border-t">
                  <td className="py-2">{c.parent_id ? "↳ " : ""}{c.name}</td>
                  <td className="py-2 font-mono text-xs">{c.slug}</td>
                  <td className="py-2">{c.product_count}</td>
                  <td className="py-2"><StatusBadge status={c.is_active ? "active" : "inactive"} /></td>
                  <td className="py-2 text-right">
                    <Button size="icon-sm" variant="ghost" aria-label="Edit" onClick={() => setEditing(c)}><Pencil /></Button>
                    <Button size="icon-sm" variant="ghost" aria-label="Delete" className="text-destructive" onClick={() => confirm(`Delete ${c.name}?`) && del.mutate(c.id)}><Trash2 /></Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      )}
      <Dialog open={editing !== null} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>{editing === "new" ? "New category" : "Edit category"}</DialogTitle></DialogHeader>
          {editing !== null && <CategoryForm category={editing === "new" ? null : editing} all={q.data ?? []} onDone={() => setEditing(null)} />}
        </DialogContent>
      </Dialog>
    </>
  );
}

function CategoryForm({ category, all, onDone }: { category: Category | null; all: Category[]; onDone: () => void }) {
  const qc = useQueryClient();
  const [active, setActive] = useState(category?.is_active ?? true);
  const [error, setError] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const save = useMutation({
    mutationFn: (body: unknown) => api(category ? `/admin/categories/${category.id}` : "/admin/categories", { method: category ? "PUT" : "POST", body }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["admin", "categories"] }); toast.success("Saved"); onDone(); },
    onError: (e) => { if (e instanceof ApiError) { setError(e.message); setErrors(e.fieldErrors()); } },
  });
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      const v = formValues(e.currentTarget);
      save.mutate({ name: v.name, slug: v.slug, description: v.description || null, sort_order: Number(v.sort_order || 0), parent_id: v.parent_id ? Number(v.parent_id) : null, is_active: active });
    }}>
      <FormError message={error} />
      <TextField label="Name" name="name" defaultValue={category?.name} required error={errors.name} />
      <TextField label="Slug" name="slug" defaultValue={category?.slug} required error={errors.slug} hint="lowercase-with-hyphens" />
      <label className="grid gap-1.5 text-[0.8rem] font-medium">Parent
        <select name="parent_id" defaultValue={category?.parent_id ?? ""} className="h-10 rounded-lg border bg-white px-3 text-sm">
          <option value="">None (top level)</option>
          {all.filter((c) => c.id !== category?.id && !c.parent_id).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      </label>
      <TextAreaField label="Description" name="description" defaultValue={category?.description ?? ""} rows={3} />
      <TextField label="Sort order" name="sort_order" type="number" defaultValue={category?.sort_order ?? 0} />
      <label className="flex items-center gap-2 text-sm"><Switch checked={active} onCheckedChange={(v) => setActive(!!v)} /> Active</label>
      <SubmitButton pending={save.isPending}>Save</SubmitButton>
    </form>
  );
}
