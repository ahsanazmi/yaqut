"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { MapPin, Plus } from "lucide-react";
import { EmptyState, LoadingRows } from "@/components/dashboard/ui";
import { AddressForm } from "@/components/storefront/address-form";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/lib/api/client";
import type { Address } from "@/lib/types";

export default function AddressesPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["addresses"], queryFn: () => api<Address[]>("/account/addresses") });
  const [editing, setEditing] = useState<Address | "new" | null>(null);
  const del = useMutation({
    mutationFn: (id: string) => api(`/account/addresses/${id}`, { method: "DELETE" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["addresses"] }); toast.success("Address removed"); },
  });
  return (
    <div>
      <div className="mb-6 flex items-center justify-between">
        <h1 className="display text-4xl">Addresses</h1>
        <Button className="rounded-full" onClick={() => setEditing("new")}><Plus /> Add address</Button>
      </div>
      {q.isLoading ? <LoadingRows rows={3} /> : !q.data?.length ? (
        <EmptyState icon={MapPin} title="No saved addresses" description="Add an address to check out faster." />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {q.data.map((a) => (
            <div key={a.id} className="border bg-card p-5 text-sm">
              <div className="mb-2 flex items-center gap-2">
                <span className="font-medium">{a.full_name}</span>
                {a.label && <span className="text-xs text-muted-foreground">· {a.label}</span>}
                {a.is_default_shipping && <span className="ml-auto rounded-full bg-burgundy/10 px-2 text-xs text-burgundy">Default</span>}
              </div>
              <p className="text-muted-foreground">{[a.line1, a.line2, a.landmark].filter(Boolean).join(", ")}<br />{a.city}, {a.state} {a.postal_code}<br />{a.phone}</p>
              <div className="mt-4 flex gap-3">
                <button className="text-burgundy hover:underline" onClick={() => setEditing(a)}>Edit</button>
                <button className="text-destructive hover:underline" onClick={() => confirm("Remove this address?") && del.mutate(a.id)}>Remove</button>
              </div>
            </div>
          ))}
        </div>
      )}
      <Dialog open={editing !== null} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader><DialogTitle>{editing === "new" ? "New address" : "Edit address"}</DialogTitle></DialogHeader>
          {editing !== null && (
            <AddressForm address={editing === "new" ? null : editing} onSaved={() => { qc.invalidateQueries({ queryKey: ["addresses"] }); setEditing(null); toast.success("Address saved"); }} />
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
