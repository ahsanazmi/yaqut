"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { DataTable } from "@/components/dashboard/data-table";
import { ErrorState, LoadingRows, PageHeader, Panel, StatCard, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { hasPermission, useMe } from "@/hooks/use-auth";
import { api } from "@/lib/api/client";
import type { CustomerDetail } from "@/lib/admin-types";
import { fmtDate, fmtDateTime, money } from "@/lib/format";

export function AdminCustomerView({ userId }: { userId: string }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const q = useQuery({ queryKey: ["admin", "customer", userId], queryFn: () => api<CustomerDetail>(`/admin/customers/${userId}`) });
  const [open, setOpen] = useState(false);
  const setStatus = useMutation({
    mutationFn: (body: { status: string; reason: string }) => api(`/admin/users/${userId}/status`, { method: "POST", body }),
    onSuccess: (_, v) => {
      qc.invalidateQueries({ queryKey: ["admin", "customer", userId] });
      qc.invalidateQueries({ queryKey: ["admin", "customers"] });
      toast.success(v.status === "suspended" ? "Account suspended and signed out everywhere" : "Account reactivated");
      setOpen(false);
    },
  });

  if (q.isLoading) return <LoadingRows rows={5} />;
  if (q.error || !q.data) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const u = q.data;
  const suspended = u.status === "suspended";
  return (
    <>
      <PageHeader
        back={{ href: "/admin/customers", label: "Customers" }}
        title={u.full_name ?? u.email}
        description={u.email}
        actions={
          <>
            <StatusBadge status={u.status} />
            {hasPermission(me, "users:manage") && (
              <Button size="sm" variant={suspended ? "outline" : "destructive"} onClick={() => { setStatus.reset(); setOpen(true); }}>
                {suspended ? "Reactivate" : "Suspend account"}
              </Button>
            )}
          </>
        }
      />
      {suspended && u.suspended_reason && (
        <p className="mb-6 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm">Suspended: {u.suspended_reason}</p>
      )}
      <div className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Paid orders" value={u.order_count} />
        <StatCard label="Lifetime spend" value={money(u.total_spend_paise)} hint="Net of refunds" />
        <StatCard label="Joined" value={fmtDate(u.created_at)} />
        <StatCard label="Last sign-in" value={u.last_login_at ? fmtDate(u.last_login_at) : "Never"} hint={u.email_verified ? "Email verified" : "Email not verified"} />
      </div>
      <Panel title="Recent orders">
        {u.orders.length === 0 ? <p className="text-sm text-muted-foreground">No orders yet.</p> : (
          <DataTable
            rows={u.orders}
            rowKey={(o) => o.id}
            columns={[
              { header: "Order", cell: (o) => <Link href={`/admin/orders/${o.id}`} className="font-medium hover:text-burgundy">{o.order_number}</Link> },
              { header: "Placed", cell: (o) => fmtDateTime(o.created_at) },
              { header: "Status", cell: (o) => <StatusBadge status={o.status} /> },
              { header: "Payment", cell: (o) => <StatusBadge status={o.payment_status} /> },
              { header: "Total", align: "right", cell: (o) => money(o.total_paise) },
            ]}
          />
        )}
      </Panel>
      <ActionDialog
        open={open}
        onOpenChange={setOpen}
        title={suspended ? "Reactivate this account?" : "Suspend this account?"}
        description={suspended ? "They will be able to sign in and order again." : "They are signed out of every device and cannot sign in until reactivated. Existing orders continue."}
        submitLabel={suspended ? "Reactivate" : "Suspend"}
        destructive={!suspended}
        pending={setStatus.isPending}
        error={setStatus.error}
        onSubmit={(v) => setStatus.mutate({ status: suspended ? "active" : "suspended", reason: v.reason })}
      >
        <Field label="Reason (kept in the audit log)" name="reason">
          <Textarea id="reason" name="reason" required minLength={3} maxLength={255} className="bg-white" />
        </Field>
      </ActionDialog>
    </>
  );
}
