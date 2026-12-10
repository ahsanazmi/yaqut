"use client";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { FormError, SubmitButton, formValues } from "@/components/form";
import { ApiError } from "@/lib/api/client";

export function errorMessage(error: unknown): string | null {
  if (!error) return null;
  if (error instanceof ApiError) {
    const fields = Object.entries(error.fieldErrors());
    return fields.length ? fields.map(([k, v]) => `${k.replaceAll("_", " ")}: ${v}`).join(" · ") : error.message;
  }
  return error instanceof Error ? error.message : "Something went wrong";
}

/**
 * A dialog wrapping a native form. Fields are plain inputs passed as children (with `name`s);
 * on submit their values are handed to `onSubmit`. Pass the mutation's error to show API problems.
 */
export function ActionDialog({
  open,
  onOpenChange,
  title,
  description,
  submitLabel = "Save",
  destructive,
  pending,
  error,
  onSubmit,
  children,
  wide,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: React.ReactNode;
  submitLabel?: string;
  destructive?: boolean;
  pending?: boolean;
  error?: unknown;
  onSubmit: (values: Record<string, string>, form: HTMLFormElement) => void;
  children?: React.ReactNode;
  wide?: boolean;
}) {
  const message = errorMessage(error);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={wide ? "sm:max-w-2xl" : undefined}>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            onSubmit(formValues(e.currentTarget), e.currentTarget);
          }}
        >
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            {description && <DialogDescription>{description}</DialogDescription>}
          </DialogHeader>
          {children && <div className="grid max-h-[65vh] gap-4 overflow-y-auto px-0.5 py-1">{children}</div>}
          <FormError message={message} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <SubmitButton pending={pending} variant={destructive ? "destructive" : "default"}>
              {submitLabel}
            </SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
