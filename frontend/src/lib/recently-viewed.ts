const KEY = "recently_viewed";
const MAX = 12;

export function pushRecentlyViewed(productId: string) {
  try {
    const ids: string[] = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    const next = [productId, ...ids.filter((i) => i !== productId)].slice(0, MAX);
    localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    /* storage unavailable */
  }
}

export function getRecentlyViewed(exclude?: string): string[] {
  try {
    return (JSON.parse(localStorage.getItem(KEY) ?? "[]") as string[]).filter((i) => i !== exclude);
  } catch {
    return [];
  }
}
