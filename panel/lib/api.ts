export type Counts = { queued: number; processing: number; done: number; failed: number };

export type RequestRow = {
  key: string;
  status: string;
  contact: { email: string; name: string; phone: string };
  lines: { description: string; total: string | null; resolved: boolean }[];
  grand_total: string | null;
  created: string;
  catalog_stale: boolean;
  notes: string[];
};

export type OutboxRow = {
  id: number;
  kind: "auto" | "draft";
  status: string;
  to: string;
  subject: string;
  send_at: number;
  reasons: string[];
  attempts: number;
  last_error: string;
};

export class Unauthorized extends Error {}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { credentials: "same-origin", ...init });
  if (res.status === 401) throw new Unauthorized();
  if (!res.ok) throw new Error(`API hatası (${res.status})`);
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}
