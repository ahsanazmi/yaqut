"use client";

import { useParams } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ExternalLink, FileText } from "lucide-react";
import { ErrorState, LoadingRows, PageHeader, Panel, StatusBadge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api/client";
import { fmtDate, titleCase } from "@/lib/format";
import { hasPermission, useMe } from "@/hooks/use-auth";
import type { SellerApplication } from "@/lib/types";

export function SellerDetail() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [reason, setReason] = useState("");
  const q = useQuery({ queryKey: ["admin", "seller", id], queryFn: () => api<SellerApplication>(`/admin/sellers/${id}`) });
  const set = (s: SellerApplication) => {
    qc.setQueryData(["admin", "seller", id], s);
    qc.invalidateQueries({ queryKey: ["admin", "sellers"] });
  };
  const act = useMutation({
    mutationFn: ({ action, body }: { action: string; body?: unknown }) =>
      api<SellerApplication>(`/admin/sellers/${id}/${action}`, { method: "POST", body }),
    onSuccess: (s, v) => {
      set(s);
      setReason("");
      toast.success(`Seller ${titleCase(v.action)}d`.replace("ed d", "ed"));
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Action failed"),
  });
  const commission = useMutation({
    mutationFn: (bps: number | null) => api<SellerApplication>(`/admin/sellers/${id}/commission`, { method: "PATCH", body: { commission_rate_bps: bps } }),
    onSuccess: (s) => { set(s); toast.success("Commission updated"); },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Failed"),
  });

  async function openDoc(docId: string) {
    const w = window.open("", "_blank");
    try {
      const { url } = await api<{ url: string }>(`/admin/sellers/${id}/documents/${docId}/url`);
      if (w) w.location.href = url;
    } catch (e) {
      w?.close();
      toast.error(e instanceof ApiError ? e.message : "Cannot open document");
    }
  }
  async function reviewDoc(docId: string, status: "verified" | "rejected") {
    const note = status === "rejected" ? prompt("Reason for rejecting this document?") : null;
    if (status === "rejected" && !note) return;
    try {
      set(await api<SellerApplication>(`/admin/sellers/${id}/documents/${docId}/review`, { method: "POST", body: { status, note } }));
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Failed");
    }
  }

  if (q.isLoading) return <LoadingRows rows={8} />;
  if (q.error || !q.data) return <ErrorState error={q.error} />;
  const s = q.data;
  const canApprove = hasPermission(me, "sellers:approve");
  const canManage = hasPermission(me, "sellers:manage");

  return (
    <>
      <PageHeader title={s.store?.name ?? s.legal_name} back={{ href: "/admin/sellers", label: "Sellers" }} description={<StatusBadge status={s.status} />} />
      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <div className="grid gap-6">
          <Panel title="Business details">
            <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
              {[
                ["Legal name", s.legal_name],
                ["Business type", titleCase(s.business_type)],
                ["Phone", s.contact_phone],
                ["PAN", s.pan_last4 ? `••••••${s.pan_last4}` : "-"],
                ["GSTIN", s.gstin ?? "Not registered"],
                ["Address", [s.address.line1, s.address.line2, s.address.city, s.address.state, s.address.postal_code].filter(Boolean).join(", ")],
                ["Submitted", fmtDate(s.submitted_at)],
                ["Approved", fmtDate(s.approved_at)],
              ].map(([k, v]) => (
                <div key={k}><dt className="text-xs text-muted-foreground">{k}</dt><dd>{v}</dd></div>
              ))}
            </dl>
            {s.store?.description && <p className="mt-4 border-t pt-4 text-sm text-muted-foreground">{s.store.description}</p>}
          </Panel>
          <Panel title="Documents">
            {!s.documents.length ? <p className="text-sm text-muted-foreground">No documents uploaded.</p> : (
              <ul className="divide-y">
                {s.documents.map((d) => (
                  <li key={d.id} className="flex flex-wrap items-center gap-3 py-3 text-sm">
                    <FileText className="size-4 text-muted-foreground" />
                    <span className="flex-1">{titleCase(d.doc_type)} <span className="text-xs text-muted-foreground">({d.original_name})</span></span>
                    <StatusBadge status={d.status} />
                    {canApprove && (
                      <>
                        <Button size="sm" variant="outline" onClick={() => openDoc(d.id)}><ExternalLink /> View</Button>
                        {d.status !== "verified" && <Button size="sm" variant="outline" onClick={() => reviewDoc(d.id, "verified")}>Verify</Button>}
                        {d.status !== "rejected" && <Button size="sm" variant="ghost" className="text-destructive" onClick={() => reviewDoc(d.id, "rejected")}>Reject</Button>}
                      </>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel title="Payout account">
            {s.payout_account ? (
              <p className="text-sm">{s.payout_account.account_holder} · ••••{s.payout_account.account_last4} · {s.payout_account.ifsc} {s.payout_account.bank_name && `· ${s.payout_account.bank_name}`}</p>
            ) : <p className="text-sm text-muted-foreground">Not provided.</p>}
          </Panel>
        </div>
        <aside className="grid content-start gap-6">
          <Panel title="Decision">
            <div className="grid gap-3">
              {s.rejection_reason && <p className="text-sm text-destructive">{s.rejection_reason}</p>}
              {(s.status === "submitted" || s.status === "rejected") && canApprove && (
                <Button className="rounded-full" disabled={act.isPending} onClick={() => act.mutate({ action: "approve" })}>Approve seller</Button>
              )}
              {(s.status === "submitted" && canApprove) || (s.status === "approved" && canManage) ? (
                <>
                  <Textarea placeholder={s.status === "approved" ? "Reason for suspension" : "What needs to change?"} value={reason} onChange={(e) => setReason(e.target.value)} className="bg-white" />
                  <Button variant="outline" className="rounded-full text-destructive" disabled={reason.trim().length < 3 || act.isPending}
                    onClick={() => act.mutate({ action: s.status === "approved" ? "suspend" : "reject", body: { reason } })}>
                    {s.status === "approved" ? "Suspend seller" : "Request changes"}
                  </Button>
                </>
              ) : null}
              {s.status === "suspended" && canManage && (
                <Button className="rounded-full" onClick={() => act.mutate({ action: "reactivate" })}>Reactivate seller</Button>
              )}
            </div>
          </Panel>
          {hasPermission(me, "commissions:manage") && (
            <Panel title="Commission" description="Leave empty to use the platform default.">
              <form className="flex gap-2" onSubmit={(e) => {
                e.preventDefault();
                const v = new FormData(e.currentTarget).get("pct") as string;
                commission.mutate(v === "" ? null : Math.round(Number(v) * 100));
              }}>
                <Input name="pct" type="number" step="0.01" min="0" max="100" placeholder="e.g. 12.5" defaultValue={s.commission_rate_bps != null ? s.commission_rate_bps / 100 : ""} className="bg-white" />
                <Button variant="outline" disabled={commission.isPending}>Save</Button>
              </form>
            </Panel>
          )}
        </aside>
      </div>
    </>
  );
}
