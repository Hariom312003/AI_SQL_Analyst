// The access token lives only in memory; the refresh token is an httpOnly cookie.
let token: string | null = null;
let refreshing: Promise<boolean> | null = null;

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export const setToken = (value: string | null) => { token = value; };
export const getToken = () => token;

async function doRefresh(): Promise<boolean> {
  const run = async () => {
    const res = await fetch("/api/v1/auth/refresh", { method: "POST" });
    token = res.ok ? (await res.json()).access_token : null;
    return res.ok;
  };
  // Refresh tokens are single use, so tabs must take turns.
  return navigator.locks ? navigator.locks.request("refresh", run) : run();
}

export function refresh(): Promise<boolean> {
  refreshing ??= doRefresh().finally(() => { refreshing = null; });
  return refreshing;
}

async function failure(res: Response) {
  const body = await res.json().catch(() => null);
  const detail = body?.detail;
  const message = Array.isArray(detail)
    ? detail.map((d: { loc: string[]; msg: string }) => `${d.loc.at(-1)}: ${d.msg}`).join("; ")
    : detail || `Request failed (${res.status})`;
  return new ApiError(res.status, message);
}

export async function request(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(init.headers);
  if (token) headers.set("authorization", `Bearer ${token}`);
  if (typeof init.body === "string") headers.set("content-type", "application/json");
  const res = await fetch(`/api/v1${path}`, { ...init, headers });
  if (res.status === 401 && retry && !/^\/auth\/(login|register|refresh|invitations|password|options)/.test(path)) {
    if (await refresh()) return request(path, init, false);
    window.location.assign("/login");
  }
  if (!res.ok) throw await failure(res);
  return res;
}

export async function api<T = unknown>(path: string, method = "GET", body?: unknown): Promise<T> {
  const res = await request(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
  return (res.status === 204 ? undefined : await res.json()) as T;
}

/** POST with upload progress (fetch cannot report it). */
export async function upload<T>(form: FormData, onProgress: (percent: number) => void): Promise<T> {
  await refresh();
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/v1/datasets");
    xhr.setRequestHeader("authorization", `Bearer ${token}`);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.round((e.loaded / e.total) * 100));
    xhr.onload = () => {
      let body: any = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      if (xhr.status < 300) resolve(body);
      else reject(new ApiError(xhr.status, body?.detail || `Upload failed (${xhr.status})`));
    };
    xhr.onerror = () => reject(new ApiError(0, "Upload failed: network error."));
    xhr.send(form);
  });
}

export async function stream(path: string, body: unknown, onEvent: (name: string, data: any) => void) {
  const res = await request(path, { method: "POST", body: JSON.stringify(body) });
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += value;
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const [first, second] = buffer.slice(0, end).split("\n");
      buffer = buffer.slice(end + 2);
      onEvent(first.slice(7), JSON.parse(second.slice(6)));
    }
  }
}

export async function download(path: string, filename: string) {
  const blob = await (await request(path)).blob();
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
}
