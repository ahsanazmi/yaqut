"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { api, ApiError } from "@/lib/api/client";

/** Runs the confirm or unsubscribe call from an emailed link. */
export function NewsletterAction({ kind }: { kind: "confirm" | "unsubscribe" }) {
  const params = useSearchParams();
  const token = params.get("token");
  const id = params.get("id");
  const valid = !!token && (kind === "confirm" || !!id);
  const [state, setState] = useState<"pending" | "ok" | "error">(valid ? "pending" : "error");
  const [message, setMessage] = useState(valid ? "" : "This link is incomplete.");
  const sent = useRef(false);

  useEffect(() => {
    if (!valid || sent.current) return;
    sent.current = true;
    const body = kind === "confirm" ? { token } : { token, id };
    api(`/newsletter/${kind}`, { method: "POST", body })
      .then(() => setState("ok"))
      .catch((e) => {
        setState("error");
        setMessage(e instanceof ApiError ? e.message : "Something went wrong.");
      });
  }, [valid, kind, token, id]);

  return (
    <div className="mx-auto max-w-md space-y-6 px-4 py-24 text-center">
      <h1 className="display text-4xl">{kind === "confirm" ? "Newsletter" : "Unsubscribe"}</h1>
      {state === "pending" && <Loader2 className="mx-auto animate-spin text-burgundy" />}
      {state === "ok" && (
        <p className="text-muted-foreground">
          {kind === "confirm"
            ? "Thank you, your subscription is confirmed. Every email includes a link to unsubscribe."
            : "You have been unsubscribed and will not receive further newsletter emails."}
        </p>
      )}
      {state === "error" && <p className="text-destructive">{message}</p>}
      <Link href="/shop" className="inline-block text-burgundy hover:underline">Continue shopping</Link>
    </div>
  );
}
