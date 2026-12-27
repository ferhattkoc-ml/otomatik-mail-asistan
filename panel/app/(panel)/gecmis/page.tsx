"use client";

import { useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, Table } from "@/components/ui";
import { api, AuditRow, STATUS_LABEL, Unauthorized } from "@/lib/api";

const ACTION_LABEL: Record<string, string> = {
  "outbox.approve": "Taslak onaylandı", "outbox.discard": "Taslak silindi", "outbox.cancel": "Otomatik cevap iptal edildi",
  "request.status": "Talep durumu değişti", "catalog.upload": "Katalog dosyası yüklendi", "catalog.apply": "Yeni katalog uygulandı",
  "catalog.rollback": "Katalog eski sürüme döndürüldü", "catalog.maintenance": "Güncelleniyor kipi", "catalog.checked": "Fiyatlar doğru diye onaylandı",
  "catalog.item": "Katalog kaydı düzenlendi", "catalog.sync_config": "Katalog kaynağı ayarı", "catalog.sync_run": "Katalog kaynağı okundu",
  "catalog.sync_token": "Katalog gönderim anahtarı yenilendi", "catalog.webhook": "Katalog başka bir sistemden geldi",
  "settings.provider": "Yapay zekâ servisi/modeli değişti", "settings.key": "API anahtarı değişti", "settings.test": "Servis bağlantısı denendi",
  "claim.assign": "İlgilenen kişi değişti", "conversation.takeover": "Konuşma devralındı", "conversation.giveback": "Konuşma asistana verildi",
  "user.create": "Kullanıcı eklendi", "user.role": "Kullanıcı rolü değişti", "user.active": "Kullanıcı açıldı/kapatıldı",
  "user.reset": "Parola sıfırlandı", "user.password": "Parola değiştirildi",
  "privacy.retention": "Saklama süresi değişti", "privacy.purge": "Süresi dolanlar temizlendi", "privacy.forget": "Gönderici verisi silindi",
  "settings.oauth": "Google/Microsoft bağlantı ayarı değişti", "settings.oauth_connect": "Google/Microsoft ile bağlanıldı",
  "settings.mailbox": "Mail kutusu değişti", "settings.mailbox_test": "Mail kutusu denendi",
  "settings.webhook": "Bildirim adresi değişti", "settings.webhook_test": "Bildirim adresi denendi",
  "catalog.item_add": "Kataloğa ürün eklendi", "company_info.save": "Firma bilgileri değişti",
  "connector.build": "Stok programı bağlantısı hazırlandı", "connector.run": "Stok programından okundu", "connector.schema": "Stok programı tabloları listelendi",
  "connector.set": "Stok programı bağlantısı değişti", "connector.template": "Stok programı şablonu seçildi", "connector.test": "Stok programı bağlantısı denendi",
  "customer_price.create": "Müşteri fiyatı eklendi", "customer_price.update": "Müşteri fiyatı değişti", "customer_price.delete": "Müşteri fiyatı silindi",
  "outbox.edit": "Taslak metni düzenlendi", "privacy.memory_days": "Müşteri hafızası süresi değişti", "request.quote": "Teklif taslağı hazırlandı",
  "settings.layers": "Görev başına model seçimi değişti", "settings.quote": "Teklif geçerlilik süresi değişti", "settings.stock_display": "Stok gösterimi değişti",
  "settings.web_form": "Web formu ayarı değişti", "settings.weekly_summary": "Haftalık özet ayarı değişti",
  "pricing.set": "Model fiyatı girildi", "pricing.remove": "Model fiyatı silindi",
  "user.code": "Parola kodu gönderildi", "user.email": "Kullanıcı e-postası değişti", "user.invite": "Kullanıcıya davet gönderildi",
  "role.create": "Rol oluşturuldu", "role.update": "Rol güncellendi", "role.delete": "Rol silindi",
  "catalog.bulk_edit": "Katalog toplu düzenlendi", "catalog.low_stock": "Az stok sınırı değişti",
};
const ACTOR_LABEL: Record<string, string> = { webhook: "Otomatik (stok sistemi)" };
// Kayıtlar kod tabanındaki kısa değerlerle saklanır; ekranda Türkçe karşılığı gösterilir.
const WORDS: Record<string, string> = {
  true: "açık", false: "kapalı", admin: "Yönetici", operator: "Operatör", insan: "insan", asistan: "asistan",
  draft: "taslak", sent: "gönderildi", pending: "bekliyor", approved: "onaylandı", discarded: "silindi", cancelled: "iptal edildi",
  ok: "başarılı", error: "başarısız", failed: "başarısız", unchanged: "değişmedi", applied: "uygulandı", skipped: "atlandı",
  fixed: "sabit", percent: "yüzde", exact: "tam sayı", range: "aralık", provider: "servis", layers: "görev başına model",
};
const TARGET_PREFIX: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^outbox:(\d+)$/, (m) => `Kayıt #${m[1]}`], [/^customer_price:(\d+)$/, (m) => `Müşteri tanımı #${m[1]}`],
  [/^catalog:(\d+)$/, (m) => `Katalog sürümü ${m[1]}`], [/^sha:/, () => ""], [/^rol #(\d+)$/, () => "Özel rol"],
];
const HIDDEN_TARGETS = new Set(["validity_days", "web_form", "provider", "layers", "catalog"]);
const DAYS = new Set(["privacy.retention", "privacy.memory_days"]);
const COUNTS = new Set(["privacy.purge", "privacy.forget"]);

function target(t: string): string {
  if (!t || HIDDEN_TARGETS.has(t)) return "";
  for (const [re, f] of TARGET_PREFIX) { const m = t.match(re); if (m) return f(m); }
  return t;
}
function value(a: AuditRow, v: string): string {
  if (!v) return "";
  if (a.action === "request.status") return STATUS_LABEL[v] ?? v;
  if (a.action === "settings.weekly_summary") return v === "1" ? "açık" : v === "0" ? "kapalı" : v;
  if (DAYS.has(a.action) && /^\d+$/.test(v)) return `${v} gün`;
  if (COUNTS.has(a.action) && /^\d+$/.test(v)) return `${v} kayıt`;
  if (a.action === "outbox.approve" || a.action === "outbox.discard" || a.action === "outbox.cancel") return v.split("/").map((x) => WORDS[x] ?? x).join(" / ");
  if (/^rol #\d+$/.test(v)) return "özel rol";
  return v.split("/").map((x) => WORDS[x] ?? x).join("/");
}
function detail(a: AuditRow): string {
  const t = target(a.target);
  const o = value(a, a.old), n = value(a, a.new);
  const change = o && n ? `${o} → ${n}` : n || o;
  return [t, change].filter(Boolean).join(": ") || "-";
}

export default function HistoryPage() {
  const [rows, setRows] = useState<AuditRow[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<AuditRow[]>("/api/audit?limit=100").then(setRows).catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Geçmiş alınamadı."); });
  }, []);
  if (!rows) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  return (
    <>
      <PageHead title="Etkinlik geçmişi" lead="Panelde kimin ne zaman ne yaptığı (son 100 işlem). Müşteri yazışması veya şifre gibi gizli bilgiler burada tutulmaz." />
      {rows.length === 0 ? <Empty title="Henüz kayıt yok" /> : (
        <Table>
          <thead><tr><th>Ne zaman</th><th>Kim</th><th>Ne yaptı</th><th>Ayrıntı</th></tr></thead>
          <tbody>{rows.map((a) => (
            <tr key={a.id}><td>{new Date(a.at * 1000).toLocaleString("tr-TR")}</td><td>{ACTOR_LABEL[a.actor] ?? a.actor}</td><td>{ACTION_LABEL[a.action] ?? a.action}</td>
              <td>{detail(a)}</td></tr>
          ))}</tbody>
        </Table>
      )}
    </>
  );
}
