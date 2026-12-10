"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { FormError, SubmitButton, TextField, formValues } from "@/components/form";
import { Panel, Spinner } from "@/components/dashboard/ui";
import { useMe, type Me } from "@/hooks/use-auth";
import { api, ApiError } from "@/lib/api/client";

export default function ProfilePage() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const [pwError, setPwError] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const profile = useMutation({
    mutationFn: (body: unknown) => api<Me>("/auth/me", { method: "PATCH", body }),
    onSuccess: (u) => { qc.setQueryData(["me"], u); toast.success("Profile updated"); setErrors({}); },
    onError: (e) => e instanceof ApiError && (setErrors(e.fieldErrors()), toast.error(e.message)),
  });
  const password = useMutation({
    mutationFn: (body: unknown) => api("/auth/change-password", { method: "POST", body }),
    onSuccess: () => { toast.success("Password changed. Other devices were signed out."); setPwError(null); },
    onError: (e) => setPwError(e instanceof ApiError ? (e.problem.errors?.[0]?.msg.replace(/^Value error, /, "") ?? e.message) : "Failed"),
  });
  if (!me) return <Spinner />;
  return (
    <div className="grid gap-6">
      <h1 className="display text-4xl">Profile & security</h1>
      <Panel title="Profile">
        <form className="grid gap-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); const v = formValues(e.currentTarget); profile.mutate({ full_name: v.full_name, phone: v.phone || null }); }}>
          <TextField label="Full name" name="full_name" defaultValue={me.full_name} required error={errors.full_name} />
          <TextField label="Phone" name="phone" type="tel" defaultValue={me.phone ?? ""} error={errors.phone} />
          <TextField label="Email" name="email" defaultValue={me.email} disabled hint={me.email_verified ? "Verified" : "Not verified"} />
          <div className="sm:col-span-2"><SubmitButton pending={profile.isPending}>Save</SubmitButton></div>
        </form>
      </Panel>
      <Panel title="Change password">
        <form className="grid max-w-md gap-4" onSubmit={(e) => {
          e.preventDefault();
          const form = e.currentTarget;
          const v = formValues(form);
          if (v.new_password !== v.confirm) return setPwError("Passwords do not match");
          password.mutate({ current_password: v.current_password, new_password: v.new_password }, { onSuccess: () => form.reset() });
        }}>
          <FormError message={pwError} />
          <TextField label="Current password" name="current_password" type="password" autoComplete="current-password" required />
          <TextField label="New password" name="new_password" type="password" autoComplete="new-password" required hint="8+ characters, letters and numbers" />
          <TextField label="Confirm new password" name="confirm" type="password" autoComplete="new-password" required />
          <div><SubmitButton pending={password.isPending}>Change password</SubmitButton></div>
        </form>
      </Panel>
    </div>
  );
}
