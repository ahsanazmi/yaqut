/**
 * Server-side fetch helpers for public (unauthenticated) catalog data used by
 * SEO-rendered pages. Never put secrets here: these responses may be cached.
 */
const ORIGIN = process.env.API_INTERNAL_URL ?? "http://localhost:8000";

export async function serverGet<T>(path: string): Promise<T | null> {
  try {
    const res = await fetch(`${ORIGIN}/api/v1${path}`, { headers: { Accept: "application/json" } });
    if (res.status === 404) return null;
    if (!res.ok) throw new Error(`API ${res.status} for ${path}`);
    return (await res.json()) as T;
  } catch (err) {
    console.error("serverGet failed", path, err);
    return null;
  }
}
