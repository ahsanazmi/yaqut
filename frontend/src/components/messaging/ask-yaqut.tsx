"use client";

import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { MessageSquare } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useMe } from "@/hooks/use-auth";
import { api } from "@/lib/api/client";
import type { Thread } from "@/lib/social-types";

/** Opens a support thread with YAQUT, optionally about a product or one of the customer's orders. */
export function AskYaqutButton({
  productId,
  orderId,
  label = "Ask a question",
  variant = "outline",
  className,
}: {
  productId?: string;
  orderId?: string;
  label?: string;
  variant?: "outline" | "ghost" | "link" | "default";
  className?: string;
}) {
  const { data: me } = useMe();
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const general = !productId && !orderId;
  const send = useMutation({
    mutationFn: (v: { body: string; subject?: string }) =>
      api<Thread>("/account/messages", {
        method: "POST",
        body: { product_id: productId, order_id: orderId, subject: v.subject || undefined, body: v.body },
      }),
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
        title="Message YAQUT"
        description="Ask about sizes, scripts, personalisation or delivery. We reply here and by email."
        submitLabel="Send message"
        pending={send.isPending}
        error={send.error}
        onSubmit={(v) => send.mutate({ body: v.body, subject: v.subject })}
      >
        {general && (
          <Field label="Subject" name="subject">
            <Input id="subject" name="subject" maxLength={160} placeholder="What is it about?" className="bg-white" />
          </Field>
        )}
        <Field label="Your message" name="body">
          <Textarea id="body" name="body" rows={5} required maxLength={2000} className="bg-white" />
        </Field>
      </ActionDialog>
    </>
  );
}
