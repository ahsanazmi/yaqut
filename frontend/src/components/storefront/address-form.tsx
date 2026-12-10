"use client";

import { useState } from "react";
import { Field, FormError, SubmitButton, TextField, formValues } from "@/components/form";
import { NativeSelect } from "@/components/dashboard/ui";
import { Checkbox } from "@/components/ui/checkbox";
import { api, ApiError } from "@/lib/api/client";
import { INDIAN_STATES, type Address } from "@/lib/types";

export function AddressForm({ address, onSaved, submitLabel = "Save address" }: { address?: Address | null; onSaved: (a: Address) => void; submitLabel?: string }) {
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [isDefault, setIsDefault] = useState(address?.is_default_shipping ?? false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    e.stopPropagation();
    const v = formValues(e.currentTarget);
    setPending(true);
    setErrors({});
    setError(null);
    try {
      const saved = await api<Address>(address ? `/account/addresses/${address.id}` : "/account/addresses", {
        method: address ? "PUT" : "POST",
        body: { ...v, line2: v.line2 || null, landmark: v.landmark || null, label: v.label || null, is_default_shipping: isDefault },
      });
      onSaved(saved);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrors(err.fieldErrors());
        setError(err.message);
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="grid gap-4" noValidate>
      <FormError message={error && Object.keys(errors).length ? "Please check the highlighted fields." : error} />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Full name" name="full_name" autoComplete="name" defaultValue={address?.full_name} required error={errors.full_name} />
        <TextField label="Phone" name="phone" type="tel" autoComplete="tel" defaultValue={address?.phone} required error={errors.phone} />
      </div>
      <TextField label="Address line 1" name="line1" autoComplete="address-line1" defaultValue={address?.line1} required error={errors.line1} />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Address line 2" name="line2" autoComplete="address-line2" defaultValue={address?.line2 ?? ""} />
        <TextField label="Landmark" name="landmark" defaultValue={address?.landmark ?? ""} />
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        <TextField label="City" name="city" autoComplete="address-level2" defaultValue={address?.city} required error={errors.city} />
        <Field label="State" name="state" error={errors.state}>
          <NativeSelect id="state" name="state" defaultValue={address?.state ?? ""} required>
            <option value="" disabled>Select state</option>
            {INDIAN_STATES.map((s) => <option key={s}>{s}</option>)}
          </NativeSelect>
        </Field>
        <TextField label="PIN code" name="postal_code" inputMode="numeric" autoComplete="postal-code" defaultValue={address?.postal_code} required error={errors.postal_code} />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <TextField label="Label (optional)" name="label" placeholder="Home, Office…" defaultValue={address?.label ?? ""} className="w-48" />
        <label className="flex items-center gap-2 text-sm"><Checkbox checked={isDefault} onCheckedChange={(v) => setIsDefault(!!v)} /> Default delivery address</label>
      </div>
      <div><SubmitButton pending={pending}>{submitLabel}</SubmitButton></div>
    </form>
  );
}
