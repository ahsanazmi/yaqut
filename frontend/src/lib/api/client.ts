/**
 * Browser API client.
 *
 * - Same-origin requests to /api/v1 (Next rewrites in dev, reverse proxy in prod).
 * - Auth is carried by HttpOnly cookies; the CSRF token is read from the readable
 *   `csrf_token` cookie and echoed in the X-CSRF-Token header on unsafe methods.
 * - On a 401 the client attempts one silent refresh, then retries the request.
 */

export const API_BASE = "/api/v1";

export type Problem = {
  status: number;
  code: string;
  title: string;
  detail: string;
  errors?: { loc: (string | number)[]; msg: string }[];
};

export class ApiError extends Error {
  status: number;
  code: string;
  problem: Problem;
  constructor(problem: Problem) {
    super(problem.detail || problem.title);
    this.status = problem.status;
    this.code = problem.code;
    this.problem = problem;
  }
  /** Map validation errors to { fieldName: message } for forms. */
  fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {};
    for (const e of this.problem.errors ?? []) {
      const field = String(e.loc[e.loc.length - 1]);
      out[field] = e.msg.replace(/^Value error, /, "");
    }
    return out;
  }
}

function readCookie(name: string): string | undefined {
  if (typeof document === "undefined") return undefined;
  return document.cookie
    .split("; ")
    .find((c) => c.startsWith(`${name}=`))
    ?.split("=")[1];
}

type Options = Omit<RequestInit, "body"> & {
  body?: unknown;
  query?: Record<string, string | number | boolean | undefined | null | string[]>;
  idempotencyKey?: string;
  skipRefresh?: boolean;
};

function buildUrl(path: string, query?: Options["query"]) {
  const url = new URL(`${API_BASE}${path}`, "http://placeholder");
  if (query) {
    for (const [k, v] of Object.entries(query)) {
      if (v === undefined || v === null || v === "") continue;
      if (Array.isArray(v)) v.forEach((item) => url.searchParams.append(k, item));
      else url.searchParams.set(k, String(v));
    }
  }
  return url.pathname + url.search;
}

let refreshing: Promise<boolean> | null = null;

async function refreshSession(): Promise<boolean> {
  refreshing ??= fetch(`${API_BASE}/auth/refresh`, {
    method: "POST",
    credentials: "include",
    headers: { "X-CSRF-Token": readCookie("csrf_token") ?? "" },
  })
    .then((r) => r.ok)
    .catch(() => false)
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

export async function api<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  const { body, query, idempotencyKey, skipRefresh, headers, ...rest } = opts;
  const method = (rest.method ?? "GET").toUpperCase();
  const isForm = typeof FormData !== "undefined" && body instanceof FormData;
  const h = new Headers(headers);
  if (body !== undefined && !isForm) h.set("Content-Type", "application/json");
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    h.set("X-CSRF-Token", readCookie("csrf_token") ?? "");
  }
  if (idempotencyKey) h.set("Idempotency-Key", idempotencyKey);

  const doFetch = () =>
    fetch(buildUrl(path, query), {
      ...rest,
      method,
      headers: h,
      credentials: "include",
      body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
    });

  let res = await doFetch();
  const refreshable = !path.startsWith("/auth/") || path === "/auth/me";
  if (res.status === 401 && !skipRefresh && refreshable && readCookie("logged_in")) {
    if (await refreshSession()) {
      h.set("X-CSRF-Token", readCookie("csrf_token") ?? "");
      res = await doFetch();
    }
  }
  if (res.status === 204) return undefined as T;
  const isJson = res.headers.get("content-type")?.includes("json");
  const data = isJson ? await res.json() : await res.blob();
  if (!res.ok) {
    throw new ApiError(
      isJson
        ? (data as Problem)
        : { status: res.status, code: "http_error", title: res.statusText, detail: res.statusText },
    );
  }
  return data as T;
}

export function newIdempotencyKey() {
  return crypto.randomUUID();
}
