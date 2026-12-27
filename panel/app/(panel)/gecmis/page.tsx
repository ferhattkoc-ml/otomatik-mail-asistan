"use client";

import { useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, Table } from "@/components/ui";
import { api, AuditRow, Unauthorized } from "@/lib/api";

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
};
const WORDS: Record<string, string> = { true: "açık", false: "kapalı" };
const word = (v: string) => WORDS[v] ?? (v || "-");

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
            <tr key={a.id}><td>{new Date(a.at * 1000).toLocaleString("tr-TR")}</td><td>{a.actor}</td><td>{ACTION_LABEL[a.action] ?? a.action}</td>
              <td>{a.old || a.new ? `${word(a.old)} → ${word(a.new)}` : a.target || "-"}</td></tr>
          ))}</tbody>
        </Table>
      )}
    </>
  );
}
