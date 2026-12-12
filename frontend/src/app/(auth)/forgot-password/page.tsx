"use client";

import Link from "next/link";
import { useState } from "react";
import { FormError, SubmitButton, TextField, formValues } from "@/components/form";
import { api, ApiError } from "@/lib/api/client";

export default function ForgotPasswordPage() {
  const [pending, setPending] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      await api("/auth/forgot-password", { method: "POST", body: formValues(e.currentTarget) });
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-8">
      <div className="space-y-2">
        <p className="eyebrow">Account recovery</p>
        <h1 className="display text-4xl">Forgot password</h1>
      </div>
      {done ? (
        <p className="text-muted-foreground">
          If an account exists for that email, we&apos;ve sent a link to reset your password. It expires in one hour.
        </p>
      ) : (
        <form onSubmit={onSubmit} className="space-y-4">
          <FormError message={error} />
          <TextField label="Email" name="email" type="email" autoComplete="email" required />
          <SubmitButton pending={pending} className="w-full">
            Send reset link
          </SubmitButton>
        </form>
      )}
      <Link href="/login" className="block text-center text-sm text-burgundy hover:underline">
        Back to sign in
      </Link>
    </div>
  );
}
