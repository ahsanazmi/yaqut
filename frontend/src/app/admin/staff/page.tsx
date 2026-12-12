"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ShieldCheck, UserPlus } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, LoadingRows, PageHeader, Panel, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useMe } from "@/hooks/use-auth";
import { api } from "@/lib/api/client";
import type { Role, UserBrief } from "@/lib/admin-types";
import { fmtDate } from "@/lib/format";

function RolePicker({ roles, selected, onChange, canGrantAdmin }: { roles: Role[]; selected: string[]; onChange: (r: string[]) => void; canGrantAdmin: boolean }) {
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-1 text-[0.8rem] font-medium text-ink/80">Roles</legend>
      {roles.map((r) => {
        const locked = !canGrantAdmin && (r.code === "admin" || r.code === "super_admin");
        return (
          <label key={r.code} className={`flex items-start gap-2 rounded-md border p-2.5 text-sm ${locked ? "opacity-50" : ""}`}>
            <input
              type="checkbox"
              className="mt-1"
              disabled={locked}
              checked={selected.includes(r.code)}
              onChange={(e) => onChange(e.target.checked ? [...selected, r.code] : selected.filter((c) => c !== r.code))}
            />
            <span>
              <span className="font-medium">{r.name}</span>
              <span className="block text-xs text-muted-foreground">
                {r.code === "super_admin" ? "Everything, including granting admin access" : r.permissions.join(", ") || "No permissions"}
              </span>
            </span>
          </label>
        );
      })}
    </fieldset>
  );
}

export default function AdminStaffPage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const staff = useQuery({ queryKey: ["admin", "staff"], queryFn: () => api<UserBrief[]>("/admin/staff") });
  const roles = useQuery({ queryKey: ["admin", "roles"], queryFn: () => api<Role[]>("/admin/roles") });
  const roleName = (code: string) => roles.data?.find((r) => r.code === code)?.name;
  const staffCodes = new Set(roles.data?.map((r) => r.code));
  const isSuper = !!me?.roles.includes("super_admin");

  const [mode, setMode] = useState<{ kind: "invite" } | { kind: "roles"; user: UserBrief } | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const done = (msg: string) => () => {
    qc.invalidateQueries({ queryKey: ["admin", "staff"] });
    toast.success(msg);
    setMode(null);
  };
  const invite = useMutation({
    mutationFn: (body: { email: string; full_name: string; roles: string[] }) => api("/admin/staff", { method: "POST", body }),
    onSuccess: done("Invitation sent. The link is valid for 72 hours."),
  });
  const setRoles = useMutation({
    mutationFn: ({ id, roles }: { id: string; roles: string[] }) => api(`/admin/staff/${id}/roles`, { method: "PUT", body: { roles } }),
    onSuccess: done("Roles updated"),
  });
  const active = mode?.kind === "invite" ? invite : setRoles;

  return (
    <>
      <PageHeader
        title="Staff & roles"
        description="Who can work in the YAQUT admin, and what each person can do."
        actions={<Button onClick={() => { invite.reset(); setPicked([]); setMode({ kind: "invite" }); }}><UserPlus /> Invite staff</Button>}
      />
      {staff.isLoading ? <LoadingRows /> : staff.error ? <ErrorState error={staff.error} retry={() => staff.refetch()} /> : !staff.data?.length ? (
        <EmptyState icon={ShieldCheck} title="No staff yet" />
      ) : (
        <DataTable
          rows={staff.data}
          rowKey={(u) => u.id}
          columns={[
            { header: "Name", cell: (u) => <>{u.full_name ?? "-"}{u.id === me?.id && <span className="ml-2 text-xs text-muted-foreground">(you)</span>}<div className="text-xs text-muted-foreground">{u.email}</div></> },
            {
              header: "Roles",
              cell: (u) => (
                <div className="flex flex-wrap gap-1">
                  {u.roles.filter((r) => staffCodes.has(r)).map((r) => <span key={r} className="rounded-full border bg-paper px-2 py-0.5 text-xs">{roleName(r) ?? r}</span>)}
                </div>
              ),
            },
            { header: "Status", cell: (u) => <><StatusBadge status={u.status} />{!u.last_login_at && <div className="mt-1 text-xs text-muted-foreground">Invite not yet accepted</div>}</> },
            { header: "Last sign-in", cell: (u) => <span className="text-muted-foreground">{u.last_login_at ? fmtDate(u.last_login_at) : "-"}</span> },
            {
              header: "",
              align: "right",
              cell: (u) => {
                const protectedUser = !isSuper && u.roles.some((r) => r === "admin" || r === "super_admin");
                return u.id !== me?.id && !protectedUser && (
                  <Button size="sm" variant="outline" onClick={() => { setRoles.reset(); setPicked(u.roles.filter((r) => staffCodes.has(r))); setMode({ kind: "roles", user: u }); }}>
                    Change roles
                  </Button>
                );
              },
            },
          ]}
        />
      )}
      {roles.data && (
        <Panel title="What each role can do" className="mt-6">
          <dl className="grid gap-3 text-sm md:grid-cols-2">
            {roles.data.map((r) => (
              <div key={r.code}>
                <dt className="font-medium">{r.name}</dt>
                <dd className="text-xs text-muted-foreground">{r.code === "super_admin" ? "All permissions" : r.permissions.join(", ") || "None"}</dd>
              </div>
            ))}
          </dl>
        </Panel>
      )}
      <ActionDialog
        open={mode !== null}
        onOpenChange={(v) => !v && setMode(null)}
        title={mode?.kind === "roles" ? `Roles for ${mode.user.full_name ?? mode.user.email}` : "Invite a staff member"}
        description={mode?.kind === "invite" ? "They get an email with a link to set their password." : "Removing every role takes away all admin access."}
        submitLabel={mode?.kind === "invite" ? "Send invitation" : "Save roles"}
        pending={active.isPending}
        error={active.error}
        onSubmit={(v) => {
          if (mode?.kind === "invite") {
            if (!picked.length) return toast.error("Choose at least one role");
            invite.mutate({ email: v.email.trim(), full_name: v.full_name.trim(), roles: picked });
          } else if (mode?.kind === "roles") {
            setRoles.mutate({ id: mode.user.id, roles: picked });
          }
        }}
      >
        {mode?.kind === "invite" && (
          <>
            <Field label="Full name" name="full_name"><Input id="full_name" name="full_name" required minLength={2} maxLength={120} className="h-10 bg-white" /></Field>
            <Field label="Work email" name="email"><Input id="email" name="email" type="email" required className="h-10 bg-white" /></Field>
          </>
        )}
        {roles.data && <RolePicker roles={roles.data} selected={picked} onChange={setPicked} canGrantAdmin={isSuper} />}
      </ActionDialog>
    </>
  );
}
