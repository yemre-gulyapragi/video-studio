import type { Missing, Options } from "./types";

// Üretimde arayüz ve API aynı adresten gelir. `next dev` sırasında backend'e gider.
export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ?? (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8765" : "");

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public missing: Missing[] = [],
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers = { "Content-Type": "application/json" };
  }
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    const detail = data?.detail;
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      throw new ApiError(detail.message ?? "İstek başarısız", res.status, detail.missing ?? []);
    }
    throw new ApiError(typeof detail === "string" ? detail : `İstek başarısız (${res.status})`, res.status);
  }
  return res.json() as Promise<T>;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  del: <T>(path: string) => request<T>("DELETE", path),
  upload: <T>(path: string, file: File, fields: Record<string, string> = {}) => {
    const form = new FormData();
    form.append("file", file);
    for (const [k, v] of Object.entries(fields)) form.append(k, v);
    return request<T>("POST", path, form);
  },
};

/** Çıktı klasöründeki dosya (final.mp4, kapak.jpg ...). t: önbelleği kırmak için. */
export const outputUrl = (videoId: number, name: string, t?: string) =>
  `${API_BASE}/api/videos/${videoId}/output/${name}${t ? `?t=${encodeURIComponent(t)}` : ""}`;

export function formatSeconds(total: number): string {
  if (!total) return "-";
  const m = Math.floor(total / 60);
  const s = Math.round(total % 60);
  return m ? `${m}:${String(s).padStart(2, "0")}` : `${s} sn`;
}

export const fileUrl = (rel: string) => `${API_BASE}/files/${rel}`;

let optionsPromise: Promise<Options> | null = null;
export const getOptions = () => (optionsPromise ??= api.get<Options>("/api/options"));

export function formatMinutes(total: number): string {
  if (!total) return "-";
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h ? `${h} sa ${m} dk` : `${m} dk`;
}
