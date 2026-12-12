const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });

/** All amounts from the API are integer paise. */
export function money(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return "-";
  const value = paise / 100;
  return Number.isInteger(value) ? inr.format(value).replace(/\.00$/, "") : inr.format(value);
}

export function rupeesToPaise(rupees: string | number): number {
  return Math.round(Number(rupees) * 100);
}

export function paiseToRupees(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return "";
  return (paise / 100).toFixed(2).replace(/\.00$/, "");
}

const dateFmt = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric" });
const dateTimeFmt = new Intl.DateTimeFormat("en-IN", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

export const fmtDate = (iso?: string | null) => (iso ? dateFmt.format(new Date(iso)) : "-");
export const fmtDateTime = (iso?: string | null) => (iso ? dateTimeFmt.format(new Date(iso)) : "-");

export function titleCase(s: string) {
  return s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/** "45 × 30 × 2 cm" from millimetre dimensions; null when not set. */
export function fmtDimensions(v?: { length_mm: number | null; width_mm: number | null; height_mm: number | null } | null): string | null {
  if (!v?.length_mm || !v.width_mm) return null;
  const cm = (mm: number) => (mm / 10).toLocaleString("en-IN", { maximumFractionDigits: 1 });
  return [v.length_mm, v.width_mm, v.height_mm].filter((x): x is number => !!x).map(cm).join(" × ") + " cm";
}
