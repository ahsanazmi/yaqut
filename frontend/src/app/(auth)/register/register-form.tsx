"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { FormError, SubmitButton, TextField, formValues } from "@/components/form";
import { Checkbox } from "@/components/ui/checkbox";
import { api, ApiError } from "@/lib/api/client";
import type { Me } from "@/hooks/use-auth";
import { safeNext } from "../login/login-form";

export function RegisterForm() {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [optIn, setOptIn] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const values = formValues(e.currentTarget);
    if (values.password !== values.confirm) {
      setFieldErrors({ confirm: "Passwords do not match" });
      return;
    }
    setPending(true);
    setError(null);
    setFieldErrors({});
    try {
      const { user } = await api<{ user: Me }>("/auth/register", {
        method: "POST",
        body: {
          email: values.email,
          password: values.password,
          full_name: values.full_name,
          phone: values.phone || null,
          marketing_opt_in: optIn,
        },
      });
      qc.setQueryData(["me"], user);
      router.replace(safeNext(params.get("next"), "/account?welcome=1"));
      router.refresh();
    } catch (err) {
      if (err instanceof ApiError) {
        setFieldErrors(err.fieldErrors());
        setError(err.code === "validation_failed" ? "Please fix the highlighted fields." : err.message);
      } else setError("Could not create your account. Please try again.");
      setPending(false);
    }
  }

  return (
    <div className="space-y-8">
      <div className="space-y-2">
        <p className="eyebrow">Join the gallery</p>
        <h1 className="display text-4xl">Create an account</h1>
      </div>
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <FormError message={error} />
        <TextField label="Full name" name="full_name" autoComplete="name" required error={fieldErrors.full_name} />
        <TextField label="Email" name="email" type="email" autoComplete="email" required error={fieldErrors.email} />
        <TextField label="Phone (optional)" name="phone" type="tel" autoComplete="tel" error={fieldErrors.phone} />
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            label="Password"
            name="password"
            type="password"
            autoComplete="new-password"
            required
            error={fieldErrors.password}
            hint="8+ characters, letters and numbers"
          />
          <TextField label="Confirm password" name="confirm" type="password" autoComplete="new-password" required error={fieldErrors.confirm} />
        </div>
        <label className="flex items-center gap-2 text-sm text-muted-foreground">
          <Checkbox checked={optIn} onCheckedChange={(v) => setOptIn(!!v)} />
          Send me new arrivals and offers
        </label>
        <SubmitButton pending={pending} className="w-full">
          Create account
        </SubmitButton>
      </form>
      <p className="text-center text-sm text-muted-foreground">
        Already have an account?{" "}
        <Link href="/login" className="text-burgundy hover:underline">
          Sign in
        </Link>
      </p>
    </div>
  );
}
