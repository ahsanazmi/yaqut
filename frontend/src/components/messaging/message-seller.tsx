"use client";

import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { MessageSquare } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useMe } from "@/hooks/use-auth";
import { api } from "@/lib/api/client";
import type { Thread } from "@/lib/social-types";

/** Opens a thread with a store about a product, a parcel, or in general. */
export function MessageSellerButton({
  productId,
  sellerOrderId,
  storeSlug,
  storeName,
  label = "Ask the artist",
  variant = "outline",
  className,
}: {
  productId?: string;
  sellerOrderId?: string;
  storeSlug?: string;
  storeName?: string;
  label?: string;
  variant?: "outline" | "ghost" | "link";
  className?: string;
}) {
  const { data: me } = useMe();
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const send = useMutation({
    mutationFn: (body: string) =>
      api<Thread>("/account/messages", { method: "POST", body: { product_id: productId, seller_order_id: sellerOrderId, store_slug: storeSlug, body } }),
    onSuccess: (t) => router.push(`/account/messages?c=${t.id}`),
  });
  return (
    <>
      <Button
        type="button"
        size="sm"
        variant={variant}
        className={className}
        onClick={() => (me ? (send.reset(), setOpen(true)) : router.push(`/login?next=${encodeURIComponent(pathname)}`))}
      >
        <MessageSquare /> {label}
      </Button>
      <ActionDialog
        open={open}
        onOpenChange={setOpen}
        title={`Message ${storeName ?? "the artist"}`}
        description="Ask about sizes, scripts, personalisation or delivery. For your protection, keep payment and contact details on the platform."
        submitLabel="Send message"
        pending={send.isPending}
        error={send.error}
        onSubmit={(v) => send.mutate(v.body)}
      >
        <Field label="Your message" name="body">
          <Textarea id="body" name="body" rows={5} required maxLength={2000} className="bg-white" />
        </Field>
      </ActionDialog>
    </>
  );
}
