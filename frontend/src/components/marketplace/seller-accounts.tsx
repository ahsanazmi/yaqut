"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ExternalLink, Lock, Plug, RefreshCw } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import { fmtDateTime } from "@/lib/format";
import { CAPABILITY_LABEL, type MarketplaceAccount, type MarketplaceInfo } from "@/lib/marketplace-types";

function SettingsFields({ value }: { value?: MarketplaceAccount["settings"] }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label="Stock buffer (units held back)" name="buffer_qty" hint="Publish this many fewer than you have, to protect against overselling">
        <Input id="buffer_qty" name="buffer_qty" type="number" min="0" max="100" defaultValue={value?.buffer_qty ?? 0} className="h-10 bg-white" />
      </Field>
      <Field label="Price markup (%)" name="markup" hint="Added to your website price, e.g. to cover marketplace fees">
        <Input id="markup" name="markup" type="number" min="0" max="100" step="0.01" defaultValue={(value?.price_markup_bps ?? 0) / 100} className="h-10 bg-white" />
      </Field>
      <Field label="Quantity for made-to-order items" name="untracked_qty">
        <Input id="untracked_qty" name="untracked_qty" type="number" min="1" max="999" defaultValue={value?.untracked_qty ?? 5} className="h-10 bg-white" />
      </Field>
      <label className="flex items-center gap-2 self-end pb-2 text-sm">
        <input type="checkbox" name="auto_import" defaultChecked={value?.auto_import ?? true} /> Import new orders automatically
      </label>
    </div>
  );
}

const settingsFrom = (v: Record<string, string>) => ({
  buffer_qty: Number(v.buffer_qty || 0),
  price_markup_bps: Math.round(Number(v.markup || 0) * 100),
  untracked_qty: Number(v.untracked_qty || 5),
  auto_import: v.auto_import === "on",
});

export function SellerAccounts({ marketplaces, accounts }: { marketplaces: MarketplaceInfo[]; accounts: MarketplaceAccount[] }) {
  const qc = useQueryClient();
  const [connecting, setConnecting] = useState<MarketplaceInfo | null>(null);
  const [editing, setEditing] = useState<{ account: MarketplaceAccount; market: MarketplaceInfo } | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["seller-mkt"] });
  const report = (a: MarketplaceAccount) =>
    a.status === "error" ? toast.error(a.last_error ?? "The marketplace rejected these credentials") : toast.success(`${a.display_name} is connected`);

  const connect = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<MarketplaceAccount>("/seller/marketplaces/accounts", { method: "POST", body }),
    onSuccess: (a) => { refresh(); report(a); if (a.status !== "error") setConnecting(null); },
  });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) => api<MarketplaceAccount>(`/seller/marketplaces/accounts/${id}`, { method: "PUT", body }),
    onSuccess: (a) => { refresh(); report(a); if (a.status !== "error") setEditing(null); },
  });
  const verify = useMutation({
    mutationFn: (id: string) => api<MarketplaceAccount>(`/seller/marketplaces/accounts/${id}/verify`, { method: "POST" }),
    onSuccess: (a) => { refresh(); report(a); },
    onError: (e) => toast.error(e.message),
  });
  const disconnect = useMutation({
    mutationFn: (id: string) => api(`/seller/marketplaces/accounts/${id}`, { method: "DELETE" }),
    onSuccess: () => { refresh(); toast.success("Disconnected. Stored credentials were erased."); },
    onError: (e) => toast.error(e.message),
  });
  const accountFor = (code: string) => accounts.find((a) => a.marketplace_code === code);

  return (
    <>
      <div className="grid gap-4 lg:grid-cols-2">
        {marketplaces.map((m) => {
          const a = accountFor(m.code);
          const available = m.has_adapter && m.is_enabled && m.blockers.length === 0;
          return (
            <article key={m.code} className={`rounded-lg border bg-card p-5 ${available || a ? "" : "opacity-80"}`}>
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h3 className="display text-2xl">{m.name}</h3>
                  <p className="mt-1 text-sm text-muted-foreground">{m.description}</p>
                </div>
                {a ? <StatusBadge status={a.status} /> : m.environment === "sandbox" ? <span className="rounded-full border border-gold/40 bg-gold/10 px-2.5 py-0.5 text-xs text-[#7a5d26]">Test mode</span> : null}
              </div>
              {m.capabilities.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-1">
                  {m.capabilities.map((c) => <span key={c} className="rounded-full border bg-paper px-2 py-0.5 text-xs">{CAPABILITY_LABEL[c] ?? c}</span>)}
                </div>
              )}
              {a ? (
                <div className="mt-4 grid gap-1 border-t pt-4 text-sm">
                  <p><span className="text-muted-foreground">Account:</span> {a.display_name}{a.external_account_id && <span className="font-mono text-xs text-muted-foreground"> · {a.external_account_id}</span>}</p>
                  {a.credentials_hint && <p className="flex items-center gap-1 text-xs text-muted-foreground"><Lock className="size-3" /> Encrypted · {a.credentials_hint}</p>}
                  <p className="text-xs text-muted-foreground">Verified {fmtDateTime(a.last_verified_at)} · Orders checked {fmtDateTime(a.last_order_sync_at)}</p>
                  {a.status === "pending_approval" && <p className="text-xs text-[#7a5d26]">Credentials work, but live publishing is not yet enabled on this platform.</p>}
                  {a.last_error && <p className="text-xs text-destructive">{a.last_error}</p>}
                  <div className="mt-3 flex flex-wrap gap-2">
                    <Button size="sm" variant="outline" onClick={() => { update.reset(); setEditing({ account: a, market: m }); }}>Settings</Button>
                    <Button size="sm" variant="ghost" disabled={verify.isPending} onClick={() => verify.mutate(a.id)}><RefreshCw /> Re-check</Button>
                    <Button size="sm" variant="ghost" disabled={disconnect.isPending} onClick={() => confirm(`Disconnect ${a.display_name}? Stored credentials will be erased.`) && disconnect.mutate(a.id)}>Disconnect</Button>
                  </div>
                </div>
              ) : available ? (
                <Button className="mt-4" size="sm" onClick={() => { connect.reset(); setConnecting(m); }}><Plug /> Connect</Button>
              ) : (
                <div className="mt-4 rounded-md border border-dashed bg-paper p-3 text-xs text-muted-foreground">
                  <p className="font-medium text-ink">Not available yet</p>
                  <p className="mt-1">{m.has_adapter ? m.blockers[0] : "Awaiting official API access. We only connect through each marketplace's approved API, never by imitating a browser."}</p>
                  {m.requirements && <p className="mt-2">Needs: {m.requirements}</p>}
                  {m.docs_url && <a href={m.docs_url} target="_blank" rel="noreferrer" className="mt-2 inline-flex items-center gap-1 text-emerald underline">Official API docs <ExternalLink className="size-3" /></a>}
                </div>
              )}
            </article>
          );
        })}
      </div>

      <ActionDialog
        open={!!connecting}
        onOpenChange={(v) => !v && setConnecting(null)}
        title={`Connect ${connecting?.name ?? ""}`}
        description={connecting?.environment === "sandbox" ? "Test mode: a mock marketplace. Nothing is published to a real store." : "Credentials are encrypted at rest and verified with the marketplace before use."}
        submitLabel="Verify & connect"
        wide
        pending={connect.isPending}
        error={connect.error}
        onSubmit={(v) => connecting && connect.mutate({
          marketplace_code: connecting.code,
          display_name: v.display_name,
          credentials: Object.fromEntries(connecting.credential_fields.map((f) => [f.key, v[`cred_${f.key}`] ?? ""])),
          settings: settingsFrom(v),
        })}
      >
        <Field label="Name for this account" name="display_name">
          <Input id="display_name" name="display_name" required minLength={2} maxLength={120} defaultValue={connecting?.name} className="h-10 bg-white" />
        </Field>
        {connecting?.credential_fields.map((f) => (
          <Field key={f.key} label={f.label} name={`cred_${f.key}`} hint={f.help}>
            <Input id={`cred_${f.key}`} name={`cred_${f.key}`} type={f.secret ? "password" : "text"} autoComplete="off" required className="h-10 bg-white font-mono" />
          </Field>
        ))}
        <SettingsFields />
      </ActionDialog>

      <ActionDialog
        open={!!editing}
        onOpenChange={(v) => !v && setEditing(null)}
        title={`${editing?.account.display_name ?? ""} settings`}
        description="Leave the credential fields blank to keep the stored ones."
        wide
        pending={update.isPending}
        error={update.error}
        onSubmit={(v) => {
          if (!editing) return;
          const creds = Object.fromEntries(editing.market.credential_fields.map((f) => [f.key, v[`cred_${f.key}`] ?? ""]));
          const replacing = Object.values(creds).some(Boolean);
          update.mutate({ id: editing.account.id, body: { display_name: v.display_name, settings: settingsFrom(v), ...(replacing ? { credentials: creds } : {}) } });
        }}
      >
        <Field label="Name for this account" name="display_name">
          <Input id="display_name" name="display_name" required minLength={2} maxLength={120} defaultValue={editing?.account.display_name} className="h-10 bg-white" />
        </Field>
        <SettingsFields value={editing?.account.settings} />
        <fieldset className="grid gap-3 rounded-md border p-3">
          <legend className="px-1 text-xs text-muted-foreground">Replace credentials (optional; all fields)</legend>
          {editing?.market.credential_fields.map((f) => (
            <Field key={f.key} label={f.label} name={`cred_${f.key}`} hint={f.help}>
              <Input id={`cred_${f.key}`} name={`cred_${f.key}`} type={f.secret ? "password" : "text"} autoComplete="off" className="h-10 bg-white font-mono" />
            </Field>
          ))}
        </fieldset>
      </ActionDialog>
    </>
  );
}
