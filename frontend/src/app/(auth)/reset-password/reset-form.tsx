"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { FormError, SubmitButton, TextField, formValues } from "@/components/form";
import { api, ApiError } from "@/lib/api/client";

export function ResetPasswordForm() {
  const token = useSearchParams().get("token") ?? "";
  const [pending, setPending] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const v = formValues(e.currentTarget);
    if (v.password !== v.confirm) {
      setFieldErrors({ confirm: "Passwords do not match" });
      return;
    }
    setPending(true);
    setError(null);
    setFieldErrors({});
    try {
      await api("/auth/reset-password", { method: "POST", body: { token, password: v.password } });
      setDone(true);
    } catch (err) {
      if (err instanceof ApiError) {
        setFieldErrors(err.fieldErrors());
        setError(err.message);
      } else setError("Something went wrong.");
    } finally {
      setPending(false);
    }
  }

  if (done)
    return (
      <div className="space-y-6 text-center">
        <h1 className="display text-4xl">Password updated</h1>
        <p className="text-muted-foreground">You have been signed out everywhere. Sign in with your new password.</p>
        <Link href="/login" className="text-burgundy hover:underline">
          Sign in
        </Link>
      </div>
    );

  return (
    <div className="space-y-8">
      <h1 className="display text-4xl">Choose a new password</h1>
      <form onSubmit={onSubmit} className="space-y-4">
        <FormError message={!token ? "This reset link is missing its token." : error} />
        <TextField label="New password" name="password" type="password" autoComplete="new-password" required error={fieldErrors.password} hint="8+ characters, letters and numbers" />
        <TextField label="Confirm password" name="confirm" type="password" autoComplete="new-password" required error={fieldErrors.confirm} />
        <SubmitButton pending={pending} disabled={!token} className="w-full">
          Update password
        </SubmitButton>
      </form>
    </div>
  );
}
