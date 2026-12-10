"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { FormError, SubmitButton, TextField, formValues } from "@/components/form";
import { api, ApiError } from "@/lib/api/client";
import type { Me } from "@/hooks/use-auth";

export function safeNext(next: string | null, fallback = "/account") {
  // Only allow same-site relative paths (prevents open redirects).
  return next && next.startsWith("/") && !next.startsWith("//") ? next : fallback;
}

export function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      const { user } = await api<{ user: Me }>("/auth/login", { method: "POST", body: formValues(e.currentTarget) });
      qc.setQueryData(["me"], user);
      const fallback = user.is_staff ? "/admin" : user.roles.includes("seller") ? "/seller" : "/account";
      router.replace(safeNext(params.get("next"), fallback));
      router.refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not sign in. Please try again.");
      setPending(false);
    }
  }

  return (
    <div className="space-y-8">
      <div className="space-y-2">
        <p className="eyebrow">Welcome back</p>
        <h1 className="display text-4xl">Sign in</h1>
      </div>
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <FormError message={error} />
        <TextField label="Email" name="email" type="email" autoComplete="email" required />
        <TextField label="Password" name="password" type="password" autoComplete="current-password" required />
        <div className="flex justify-end">
          <Link href="/forgot-password" className="text-sm text-emerald underline-offset-4 hover:underline">
            Forgot password?
          </Link>
        </div>
        <SubmitButton pending={pending} className="w-full">
          Sign in
        </SubmitButton>
      </form>
      <p className="text-center text-sm text-muted-foreground">
        New here?{" "}
        <Link href={`/register${params.get("next") ? `?next=${encodeURIComponent(params.get("next")!)}` : ""}`} className="text-emerald hover:underline">
          Create an account
        </Link>
      </p>
      <p className="text-center text-sm text-muted-foreground">
        Are you an artist?{" "}
        <Link href="/sell" className="text-emerald hover:underline">
          Sell your calligraphy
        </Link>
      </p>
    </div>
  );
}
