"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { api, ApiError } from "@/lib/api/client";

/** Newsletter sign-up. The server always answers the same way and emails a confirmation link (double opt-in). */
export function NewsletterForm() {
  const [email, setEmail] = useState("");
  const sub = useMutation({
    mutationFn: () => api<{ detail: string }>("/newsletter/subscribe", { method: "POST", body: { email } }),
  });
  if (sub.isSuccess) {
    return (
      <p role="status" className="mt-8 max-w-md text-sm text-gold-soft">
        Thank you. Please check your inbox and confirm your address. We won&apos;t send anything until you do.
      </p>
    );
  }
  return (
    <form
      className="mt-8 flex w-full max-w-md flex-col gap-3 sm:flex-row"
      onSubmit={(e) => {
        e.preventDefault();
        sub.mutate();
      }}
    >
      <label htmlFor="newsletter-email" className="sr-only">Email address</label>
      <input
        id="newsletter-email"
        type="email"
        required
        autoComplete="email"
        placeholder="Your email address"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        className="h-11 flex-1 rounded-full border border-paper/30 bg-transparent px-5 text-sm text-paper placeholder:text-paper/50 focus:border-gold focus:outline-none"
      />
      <button
        type="submit"
        disabled={sub.isPending}
        className="inline-flex h-11 items-center justify-center gap-2 rounded-full bg-paper px-7 text-sm text-ink transition-colors hover:bg-gold-soft disabled:opacity-60"
      >
        {sub.isPending && <Loader2 className="size-4 animate-spin" />} Subscribe
      </button>
      {sub.isError && (
        <p role="alert" className="text-sm text-red-300 sm:basis-full">
          {sub.error instanceof ApiError ? sub.error.message : "Something went wrong. Please try again."}
        </p>
      )}
    </form>
  );
}
