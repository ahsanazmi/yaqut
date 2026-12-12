import { Loader2 } from "lucide-react";

export function FullPageSpinner() {
  return (
    <div className="flex min-h-screen items-center justify-center" aria-busy="true">
      <Loader2 className="size-6 animate-spin text-burgundy" aria-label="Loading" />
    </div>
  );
}
