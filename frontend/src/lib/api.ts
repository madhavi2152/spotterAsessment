const DEFAULT_API_BASE = "http://127.0.0.1:8000";

export function getApiBase(): string {
  const fromEnv = import.meta.env.VITE_API_BASE as string | undefined;
  return (fromEnv && fromEnv.trim()) || DEFAULT_API_BASE;
}

type ApiErrorPayload =
  | { error?: { message?: string; details?: unknown } }
  | { detail?: string }
  | { message?: string };

async function extractErrorMessage(res: Response): Promise<string> {
  // Prefer JSON error.message if present; otherwise keep it short.
  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      const data = (await res.json()) as ApiErrorPayload;
      const msg = data?.error?.message || data?.detail || data?.message;
      if (msg && String(msg).trim()) return String(msg);
    } catch {
      // ignore
    }
  } else {
    // Some servers return text/html or text/plain; avoid dumping it into UI.
    try {
      const text = await res.text();
      if (text && text.length < 180) return text;
    } catch {
      // ignore
    }
  }
  return res.statusText || `Request failed (${res.status})`;
}

export async function apiGet<T>(path: string): Promise<T> {
  const url = `${getApiBase()}${path.startsWith("/") ? path : `/${path}`}`;
  const res = await fetch(url, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!res.ok) {
    const msg = await extractErrorMessage(res);
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  const url = `${getApiBase()}${path.startsWith("/") ? path : `/${path}`}`;
  const res = await fetch(url, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const msg = await extractErrorMessage(res);
    throw new Error(msg);
  }
  return (await res.json()) as T;
}


