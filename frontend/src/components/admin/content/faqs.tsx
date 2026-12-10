"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { HelpCircle, Plus } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { EmptyState, ErrorState, LoadingRows, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api/client";
import type { Faq } from "@/lib/admin-types";

export function FaqsSection() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["admin", "faqs"], queryFn: () => api<Faq[]>("/admin/cms/faqs") });
  const [editing, setEditing] = useState<Faq | "new" | null>(null);
  const current = editing && editing !== "new" ? editing : null;
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      current ? api(`/admin/cms/faqs/${current.id}`, { method: "PUT", body }) : api("/admin/cms/faqs", { method: "POST", body }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["admin", "faqs"] }); toast.success("FAQ saved"); setEditing(null); },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/admin/cms/faqs/${id}`, { method: "DELETE" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["admin", "faqs"] }); toast.success("FAQ deleted"); },
    onError: (e) => toast.error(e.message),
  });
  const groups = Object.entries(
    (q.data ?? []).reduce<Record<string, Faq[]>>((acc, f) => ((acc[f.category] ??= []).push(f), acc), {}),
  );
  const categories = groups.map(([c]) => c);

  return (
    <>
      <div className="mb-4 flex items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">Shown on the public FAQ page, grouped by category.</p>
        <Button size="sm" onClick={() => { save.reset(); setEditing("new"); }}><Plus /> New question</Button>
      </div>
      {q.isLoading ? <LoadingRows rows={3} /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !groups.length ? (
        <EmptyState icon={HelpCircle} title="No FAQs yet" />
      ) : (
        <div className="grid gap-6">
          {groups.map(([cat, items]) => (
            <section key={cat}>
              <h3 className="eyebrow mb-2">{cat}</h3>
              <ul className="divide-y rounded-lg border bg-card">
                {items.map((f) => (
                  <li key={f.id} className="flex items-start justify-between gap-4 p-3">
                    <div className="min-w-0">
                      <p className="font-medium">{f.question}</p>
                      <p className="mt-1 line-clamp-2 text-sm whitespace-pre-line text-muted-foreground">{f.answer}</p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      {!f.is_published && <StatusBadge status="draft" />}
                      <Button size="sm" variant="outline" onClick={() => { save.reset(); setEditing(f); }}>Edit</Button>
                      <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => confirm("Delete this question?") && remove.mutate(f.id)}>Delete</Button>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
      <ActionDialog
        open={editing !== null}
        onOpenChange={(v) => !v && setEditing(null)}
        title={current ? "Edit question" : "New question"}
        wide
        pending={save.isPending}
        error={save.error}
        onSubmit={(v) =>
          save.mutate({
            category: v.category.trim() || "General",
            question: v.question,
            answer: v.answer,
            sort_order: Number(v.sort_order || 0),
            is_published: v.is_published === "on",
          })
        }
      >
        <div className="grid gap-4 sm:grid-cols-[1fr_8rem]">
          <Field label="Category" name="category">
            <Input id="category" name="category" list="faq-categories" required minLength={2} maxLength={60} defaultValue={current?.category ?? "General"} className="h-10 bg-white" />
            <datalist id="faq-categories">{categories.map((c) => <option key={c} value={c} />)}</datalist>
          </Field>
          <Field label="Sort order" name="sort_order">
            <Input id="sort_order" name="sort_order" type="number" defaultValue={current?.sort_order ?? 0} className="h-10 bg-white" />
          </Field>
        </div>
        <Field label="Question" name="question">
          <Input id="question" name="question" required minLength={5} maxLength={300} defaultValue={current?.question} className="h-10 bg-white" />
        </Field>
        <Field label="Answer" name="answer" hint="Plain text; line breaks are kept">
          <Textarea id="answer" name="answer" rows={6} required minLength={2} maxLength={5000} defaultValue={current?.answer} className="bg-white" />
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" name="is_published" defaultChecked={current?.is_published ?? true} /> Published
        </label>
      </ActionDialog>
    </>
  );
}
