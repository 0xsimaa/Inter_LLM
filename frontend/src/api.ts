let csrf = "";
export const setCsrf = (t: string) => { csrf = t; };
export class ApiError extends Error { constructor(public status: number, msg: string) { super(msg); } }

export async function api<T = any>(path: string, method = "GET", body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["content-type"] = "application/json";
  if (method !== "GET") headers["x-csrf-token"] = csrf;
  let r: Response;
  try { r = await fetch("/api" + path, { method, headers, credentials: "same-origin", body: body === undefined ? (method === "GET" ? undefined : "{}") : JSON.stringify(body) }); }
  catch { throw new ApiError(0, "Backend unreachable"); }
  if (!r.ok) {
    if (r.status === 401 && path !== "/auth/login" && path !== "/auth/me") window.dispatchEvent(new Event("auth-expired"));
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new ApiError(r.status, msg);
  }
  return r.json();
}

export interface Task { id: string; project_id: number; pname: string; prompt: string; state: string; summary: string | null; error: string | null; created_at: number; updated_at: number; finished_at: number | null; stats: Record<string, number>; }
export interface TaskEvent { seq: number; ts: number; kind: string; message: string; data: Record<string, any>; }
