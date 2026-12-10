"use client";

import Link from "next/link";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { Panel, Spinner } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { useMe } from "@/hooks/use-auth";
import { api, ApiError } from "@/lib/api/client";

export default function AccountPage() {
  const { data: me, isLoading } = useMe();
  const resend = useMutation({
    mutationFn: () => api("/auth/resend-verification", { method: "POST" }),
    onSuccess: () => toast.success("Verification email sent"),
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Could not send"),
  });
  if (isLoading || !me) return <Spinner />;
  return (
    <div className="grid gap-6">
      <h1 className="display text-4xl">Assalamu alaikum, {me.full_name.split(" ")[0]}</h1>
      {!me.email_verified && (
        <div className="flex flex-wrap items-center justify-between gap-3 border border-gold/40 bg-gold/10 p-4 text-sm">
          <span>Please verify <strong>{me.email}</strong> to place orders and apply as a seller.</span>
          <Button size="sm" variant="outline" disabled={resend.isPending} onClick={() => resend.mutate()}>Resend email</Button>
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <Panel title="Orders" description="Track deliveries, request returns">
          <Link href="/account/orders" className="text-sm text-emerald hover:underline">View orders →</Link>
        </Panel>
        <Panel title="Addresses" description="Saved delivery addresses">
          <Link href="/account/addresses" className="text-sm text-emerald hover:underline">Manage →</Link>
        </Panel>
        <Panel title="Wishlist" description="Pieces you saved">
          <Link href="/wishlist" className="text-sm text-emerald hover:underline">Open wishlist →</Link>
        </Panel>
        <Panel title={me.seller_status ? "Seller centre" : "Sell with us"} description={me.seller_status ? `Status: ${me.seller_status}` : "Open your calligraphy shop"}>
          <Link href={me.seller_status === "approved" ? "/seller" : "/seller/onboarding"} className="text-sm text-emerald hover:underline">
            {me.seller_status ? "Go to seller centre →" : "Apply →"}
          </Link>
        </Panel>
      </div>
    </div>
  );
}
