const KEY = "recently_viewed";
const MAX = 12;
const listeners = new Set<() => void>();

/** useSyncExternalStore adapter: raw JSON string snapshot (stable between renders). */
export function subscribeRecentlyViewed(cb: () => void) {
  listeners.add(cb);
  window.addEventListener("storage", cb);
  return () => {
    listeners.delete(cb);
    window.removeEventListener("storage", cb);
  };
}

export function recentlyViewedSnapshot(): string {
  try {
    return localStorage.getItem(KEY) ?? "[]";
  } catch {
    return "[]";
  }
}

export function pushRecentlyViewed(productId: string) {
  try {
    const ids: string[] = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    const next = [productId, ...ids.filter((i) => i !== productId)].slice(0, MAX);
    localStorage.setItem(KEY, JSON.stringify(next));
    listeners.forEach((l) => l());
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
