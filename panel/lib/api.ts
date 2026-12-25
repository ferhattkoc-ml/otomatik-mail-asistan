export type Counts = { queued: number; processing: number; done: number; failed: number };

export const STATUS_LABEL: Record<string, string> = {
  yeni: "Yeni", arandi: "Arandı", teklif_verildi: "Teklif verildi", kapandi: "Kapandı",
};
export const STATUS_ORDER = ["yeni", "arandi", "teklif_verildi", "kapandi"] as const;

export type RequestLineRow = {
  description: string; code: string | null; quantity: string | null; in_stock: boolean | null;
  unit_price: string | null; total: string | null; resolved: boolean; note: string;
};

export type RequestRow = {
  key: string;
  status: string;
  contact: { email: string; name: string; phone: string };
  lines: RequestLineRow[];
  grand_total: string | null;
  created: string;
  catalog_stale: boolean;
  notes: string[];
};

export type OutboxRow = {
  id: number;
  body: string;
  kind: "auto" | "draft";
  status: string;
  to: string;
  subject: string;
  send_at: number;
  reasons: string[];
  attempts: number;
  last_error: string;
};

export type AuditRow = { id: number; at: number; actor: string; action: string; target: string; old: string; new: string };

export class Unauthorized extends Error {}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { credentials: "same-origin", ...init });
  if (res.status === 401) throw new Unauthorized();
  if (!res.ok) throw new Error(`API hatası (${res.status})`);
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

let csrf = "";

/** Veri değiştiren istek: CSRF belirtecini `/api/me`den alıp başlığa koyar. */
export async function send<T>(method: "PUT" | "POST", path: string, body: unknown): Promise<T> {
  if (!csrf) csrf = (await api<{ csrf_token: string }>("/api/me")).csrf_token;
  return api<T>(path, {
    method,
    headers: { "content-type": "application/json", "X-CSRF-Token": csrf },
    body: JSON.stringify(body),
  });
}
