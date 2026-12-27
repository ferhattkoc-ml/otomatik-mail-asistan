export type Counts = { queued: number; processing: number; done: number; failed: number };

export const STATUS_LABEL: Record<string, string> = {
  yeni: "Yeni", arandi: "Arandı", teklif_verildi: "Teklif verildi", siparis_onaylandi: "Sipariş onaylandı", kapandi: "Kapandı",
};
export const STATUS_ORDER = ["yeni", "arandi", "teklif_verildi", "siparis_onaylandi", "kapandi"] as const;

export type QuotePreview = {
  ok: boolean; text: string; problems: string[]; warnings: string[]; grand_total: string | null; to?: string; outbox_id?: number;
  lines: { description: string; code: string; quantity: string; unit_price: string; total: string }[];
};

export type RequestLineRow = {
  description: string; code: string | null; quantity: string | null; in_stock: boolean | null;
  unit_price: string | null; total: string | null; resolved: boolean; note: string;
};

export type Claim = {
  assignee: string; lock: { holder: string; mine: boolean; until: number } | null;
  owner: "asistan" | "insan" | "devirde" | null; owner_reason: string; users: string[];
};

export type RequestRow = {
  assignee?: string;
  owner?: string;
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
  incoming: { sender: string; name: string; subject: string; text: string; attachments: string[] } | null;
};

export type AuditRow = { id: number; at: number; actor: string; action: string; target: string; old: string; new: string };

export class Unauthorized extends Error {}
/** Sunucu isteği reddetti; `detail` sunucunun kullanıcıya yazılmış açıklamasıdır (varsa). */
export class ApiError extends Error {
  constructor(public status: number, public detail: string) { super(`API hatası (${status})`); }
}
/** Geçici parolayla girilmiş: önce parola değiştirilmeli. */
export class PasswordChangeRequired extends Error {}
export type Level = "view" | "edit";
export type Me = { username: string; role: "admin" | "operator" | "custom"; role_name: string; must_change: boolean; email: string; csrf_token: string; permissions: Record<string, Level> };
export type UserRow = { username: string; role: "admin" | "operator" | "custom"; role_id: number | null; role_name: string; active: boolean; must_change: boolean; email: string };
export const ROLE_LABEL: Record<string, string> = { admin: "Yönetici", operator: "Operatör" };
/** Kullanıcının rolünün görünen adı: özel rolde yöneticinin verdiği ad. */
export const roleLabel = (u: { role: string; role_name?: string }) => (u.role === "custom" ? u.role_name || "Özel rol" : ROLE_LABEL[u.role] ?? u.role);
export type Area = { key: string; label: string; group: string; hint: string; sensitive: boolean };
export type RoleInfo = { id: number | null; key?: string; name: string; description: string; builtin: boolean; permissions: Record<string, Level>; user_count: number };
export type RolesView = { areas: Area[]; roles: RoleInfo[] };
export class LockedByOther extends Error {
  constructor(public holder: string) { super(`${holder} düzenliyor`); }
}

/** Sekme başına rastgele kimlik: aynı kullanıcı iki sekmede çakışırsa bunu görebilsin. */
export function clientId(): string {
  let id = sessionStorage.getItem("posta_client");
  if (!id) { id = crypto.randomUUID(); sessionStorage.setItem("posta_client", id); }
  return id;
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { credentials: "same-origin", ...init });
  if (res.status === 401) throw new Unauthorized();
  if (res.status === 403 && res.headers.get("X-Password-Change")) throw new PasswordChangeRequired();
  if (res.status === 423) throw new LockedByOther(res.headers.get("X-Lock-Holder") ?? "başka bir kullanıcı");
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, typeof body.detail === "string" ? body.detail : "");
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

let csrf = "";

/** Veri değiştiren istek: CSRF belirtecini `/api/me`den alıp başlığa koyar. */
export async function send<T>(method: "PUT" | "POST" | "DELETE", path: string, body: unknown): Promise<T> {
  if (!csrf) csrf = (await api<{ csrf_token: string }>("/api/me")).csrf_token;
  return api<T>(path, {
    method,
    headers: { "content-type": "application/json", "X-CSRF-Token": csrf, "X-Client-Id": clientId() },
    body: JSON.stringify(body),
  });
}

/** Dosya yükleme: ham baytlar gövdede gider (kodlama sunucuda çözülür). */
export async function upload<T>(path: string, file: File): Promise<T> {
  if (!csrf) csrf = (await api<{ csrf_token: string }>("/api/me")).csrf_token;
  const res = await fetch(path, {
    method: "PUT", credentials: "same-origin",
    headers: { "content-type": "application/octet-stream", "X-CSRF-Token": csrf, "X-Client-Id": clientId() }, body: await file.arrayBuffer(),
  });
  if (res.status === 401) throw new Unauthorized();
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : `Yükleme başarısız (${res.status})`);
  return body as T;
}

export type CatalogVersion = { id: number; created_at: number; actor: string; note: string; item_count: number; error_count: number; active: boolean };
export type CatalogState = {
  active_id: number; maintenance: boolean; checked_on: string | null; updated_at: string | null; stale: boolean;
  max_age_days: number; has_stock: boolean; has_price: boolean; versions: CatalogVersion[];
  profile_name: string; columns: CatalogColumn[]; low_stock_threshold: number;
};
export type CatalogColumn = {
  name: string; kind: "code" | "text" | "number" | "stock" | "price" | "currency" | "vat_status" | "vat_rate";
  label: string; required: boolean; help?: string; options?: string[];
};
export type CatalogItem = {
  code: string; values: Record<string, string | number | null>; stock: number | null; updated: string | null;
  price: { amount: string; currency: string; vat_status: string; vat_rate: string | null } | null;
};
export type UploadReport = {
  fingerprint: string; item_count: number; error_count: number; errors: string[]; warnings: string[];
  diff: { added: number; removed: number; price_changed: number; stock_changed: number;
          added_sample: string[]; removed_sample: string[]; price_changed_sample: string[] };
};

export type Stats = {
  days: number; total: number; by_result: Record<string, number>; by_intent: Record<string, number>;
  handoff: number; polished: number; daily: Record<string, number>; top_reasons: { reason: string; count: number }[];
};
export type Measure = {
  days: number; mails: number; needs_reply: number;
  totals: { otomatik: number; taslak: number; insana: number; elenen: number };
  insana_detail: { silent: number; handed_off: number; auto_ve_insana: number; taslak_ve_insana: number };
  topics: { intent: string; total: number; otomatik: number; taslak: number; insana: number }[];
  reasons: { reason: string; count: number }[];
  fate: Record<"auto" | "draft", Record<"sent" | "cancelled" | "pending" | "sending" | "failed" | "none", number>>;
};
export type WeekTotals = { otomatik: number; taslak: number; insana: number; elenen: number };
export type Weekly = {
  start: string; end: string; text: string; mails: number; enabled: boolean; last: string;
  current: { mails: number; needs_reply: number; totals: WeekTotals; fate: Record<"auto" | "draft", Record<string, number>>; topics: { intent: string; total: number; otomatik: number; taslak: number; insana: number }[] };
  previous: { mails: number; needs_reply: number; totals: WeekTotals };
};
export type TotalsRow = { calls: number; input_tokens: number; output_tokens: number; cost: string; unpriced_calls: number };
export type Usage = {
  days: number; total: TotalsRow; mails: number; cost_per_mail: string | null; currency: string | null;
  by_layer: Record<string, TotalsRow>; by_model: Record<string, TotalsRow>; by_day: Record<string, TotalsRow>;
};
export type PriceRow = { model: string; input_per_mtok: string; output_per_mtok: string; cached_per_mtok: string | null; currency: string };

export const RESULT_LABEL: Record<string, string> = {
  auto: "Otomatik cevap", draft: "Taslağa düştü", skipped: "Ön elemede atlandı", rate_limited: "Hız sınırı",
  silent: "Sessiz (insanda)", handed_off: "Devir (hat çalışmadı)",
};
export const INTENT_LABEL: Record<string, string> = {
  stok_ozellik: "Stok / özellik", fiyat: "Fiyat", adet_teklif: "Adet / teklif", genel_bilgi: "Genel bilgi",
  sikayet: "Şikayet", diger: "Diğer", "-": "Anlaşılmadı / sabit cevap",
};

export type ModelEntry = {
  id: string; label: string; tier: "hizli" | "dengeli" | "guclu"; note: string; price: string; verified: boolean;
  efforts: string[]; can_disable_thinking: boolean;
};

export type Settings = {
  provider: string; model: string; effort: string; base_url: string;
  layers: Record<string, { provider: string; model: string; effort: string }>;
  catalog: Record<string, ModelEntry[]>;
  catalog_updated?: string;
  providers: { id: string; label: string; default_model: string; hint: string; custom_url: boolean; effort_supported: boolean; key_set: boolean; key_last4: string }[];
  secrets: { ready: boolean; problem: string };
  company_name: string;
  oauth: { providers: { id: string; label: string }[]; values: { provider: string; client_id: string; tenant: string; public_url: string } | null;
           connected: boolean; client_secret_set: boolean };
  mailbox: { values: Record<string, string | number> | null; password_set: boolean; last: string };
  catalog_sync?: { config: { kind: string; location?: string; query?: string; json_path?: string; interval_minutes?: number; auto_apply: boolean } | null;
    auth_set: boolean; webhook_token_set: boolean; state: { at: number; status: string; note: string } | null; kinds: string[] };
  webhook: { set: boolean; host: string; last: string };
  auto_send: { enabled: boolean; delay_seconds: number; intents: string[]; note: string };
};

export type Notice = { key: string; kind: string; label: string; ref: string; since: number };
export type Notices = { count: number; items: Notice[] };

export type Health = {
  state: "baslamadi" | "calisiyor" | "ayar_eksik" | "hata" | "durdu"; note: string; heartbeat_at: number; last_run_at: number;
  last_mail_at: number; fetch_error: string; runs: number; processed: number; failed_sends: number; missing_settings: string[];
};
export const HEALTH_LABEL: Record<string, string> = {
  baslamadi: "Asistan hiç başlamadı", calisiyor: "Asistan çalışıyor", ayar_eksik: "Ayar eksik", hata: "Asistan hata verdi", durdu: "Asistan durdu",
};


// --- harici program bağlantısı (stok/ürün veritabanı) ---------------------------------------------
export type ConnectorState = Record<string, { at: number; status: string; note: string }>;
export type ConnectorConfig = {
  name: string; options: Record<string, string>; products_every: number; stock_every: number; stock_max_age: number; auto_apply: boolean;
};
export type ConnectorView = {
  available: string[]; config: ConnectorConfig | null; password_set: boolean; state: ConnectorState; columns: string[]; secrets_ready: boolean;
};
export type SchemaTable = { key: string; schema: string | null; table: string; columns: { name: string; type: string }[] };
export type ProductMapping = { table: string; columns: Record<string, { column: string } | { value: string }> };
export type StockMapping = { table: string; code: string; quantity: string; reserved: string | null; sellable?: boolean };
export type ProgramTemplate = { id: string; name: string; dialect: string; status: "dogrulandi" | "dogrulanmadi"; note: string; verification: string };
export type Suggest = { products: ProductMapping | null; stock: StockMapping | null };
export type SchemaResult =
  | { ok: false; message: string }
  | { ok: true; dialect: string; tables: SchemaTable[]; columns: string[]; suggest: Suggest; templates: ProgramTemplate[] };
export type TemplateResult = { ok: false; message: string } | { ok: true; template: ProgramTemplate; suggest: Suggest; queries: { urun_sorgusu?: string; stok_sorgusu?: string }; missing: string[] };
export type ConnectorPreview =
  | { ok: false; message: string }
  | { ok: true;
      products?: { total: number; sample: Record<string, string>[]; matched: string[]; unused: string[]; empty: string[] };
      stock?: { total: number; in_stock: number; sample: { code: string; quantity: number }[] } };
export type ConnectorBody = {
  name: string; options: Record<string, string>; password?: string;
  products_every?: number; stock_every?: number; stock_max_age?: number; auto_apply?: boolean;
};

/** Sunucunun kullanıcıya yazılmış açıklamasını (varsa) döndürür. */
export function errorText(e: unknown, fallback: string): string {
  if (e instanceof ApiError && e.detail) return e.detail;
  return e instanceof Error && e.message ? e.message : fallback;
}

export type StockDisplayView = { mode: string; low: number; modes: { id: string; label: string }[] };

/** Katalog metin değerini gösterim için Türkçe kurala göre baş harfi büyük yazar ("cıvata" → "Cıvata"). Veri değişmez. */
export function cap(value: unknown): string {
  const t = value === null || value === undefined ? "" : String(value).trim();
  return t ? t.charAt(0).toLocaleUpperCase("tr-TR") + t.slice(1) : "";
}
