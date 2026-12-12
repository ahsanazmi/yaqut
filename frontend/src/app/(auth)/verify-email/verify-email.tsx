"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { api, ApiError } from "@/lib/api/client";

export function VerifyEmail() {
  const token = useSearchParams().get("token");
  const qc = useQueryClient();
  const [state, setState] = useState<"pending" | "ok" | "error">(token ? "pending" : "error");
  const [message, setMessage] = useState(token ? "" : "This verification link is missing its token.");
  const sent = useRef(false);

  useEffect(() => {
    if (!token || sent.current) return;
    sent.current = true;
    api("/auth/verify-email", { method: "POST", body: { token } })
      .then(() => {
        setState("ok");
        qc.invalidateQueries({ queryKey: ["me"] });
      })
      .catch((e) => {
        setState("error");
        setMessage(e instanceof ApiError ? e.message : "Verification failed.");
      });
  }, [token, qc]);

  return (
    <div className="space-y-6 text-center">
      <h1 className="display text-4xl">Email verification</h1>
      {state === "pending" && <Loader2 className="mx-auto animate-spin text-burgundy" />}
      {state === "ok" && <p className="text-muted-foreground">Thank you. Your email address is verified.</p>}
      {state === "error" && <p className="text-destructive">{message}</p>}
      <Link href="/account" className="inline-block text-burgundy hover:underline">
        Go to my account
      </Link>
    </div>
  );
}
