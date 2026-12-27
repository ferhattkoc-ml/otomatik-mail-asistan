"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { api, send, Unauthorized } from "@/lib/api";

type Privacy = { retention_days: number; memory_days: number; last_purge: string; tombstones: number };
const NAMES: Record<string, string> = { mails: "mail içeriği", outbox: "giden mail", conversations: "görüşme", requests: "talep", events: "hız sınırı kaydı", other: "diğer", memory: "müşteri hafızası kaydı" };

function summary(c: Record<string, number>): string {
  const parts = Object.entries(c).filter(([, n]) => n > 0).map(([k, n]) => `${n} ${NAMES[k] ?? k}`);
  return parts.length ? parts.join(", ") : "silinecek kayıt bulunamadı";
}

export default function PrivacyPage() {
  const [p, setP] = useState<Privacy | null>(null);
  const [days, setDays] = useState(30);
  const [memDays, setMemDays] = useState(180);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { const d = await api<Privacy>("/api/privacy"); setP(d); setDays(d.retention_days); setMemDays(d.memory_days); }
    catch (e) { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Ayarlar alınamadı."); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function run(fn: () => Promise<string>, failure: string) {
    setBusy(true); setError(""); setMessage("");
    try { setMessage(await fn()); await load(); } catch { setError(failure); }
    setBusy(false);
  }

  function forget(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const email = String(new FormData(form).get("email") ?? "").trim();
    if (!confirm(`${email} adresine ait TÜM kayıtlar kalıcı olarak silinsin mi? Bu işlem geri alınamaz.`)) return;
    void run(async () => {
      const c = await send<Record<string, number>>("POST", "/api/privacy/forget", { email });
      form.reset();
      return `Silindi: ${summary(c)}.`;
    }, "Silinemedi. Geçerli bir e-posta adresi girin.");
  }

  if (!p) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  return (
    <>
      <PageHead title="Gizlilik ve saklama" lead="Müşteri maillerinin ne kadar süre tutulacağı ve bir müşteri verisinin silinmesini istediğinde ne yapacağınız." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}

      <h2>Ne kadar süre saklansın?</h2>
      <div className="card">
        <div className="actions" style={{ marginTop: 0 }}>
          <label htmlFor="days" style={{ margin: 0, alignSelf: "center" }}>Saklama süresi (gün)</label>
          <input id="days" type="number" min={1} max={3650} value={days} onChange={(e) => setDays(Number(e.target.value))} style={{ maxWidth: 120 }} />
          <button className="primary" disabled={busy || days === p.retention_days}
                  onClick={() => run(async () => { await send("PUT", "/api/privacy/retention", { days }); return "Saklama süresi kaydedildi."; }, "Süre 1-3650 gün olmalı.")}>Kaydet</button>
          <button disabled={busy}
                  onClick={() => confirm(`${p.retention_days} günden eski mail içerikleri, giden mail metinleri ve kapanmış talepler silinsin mi?`) &&
                    run(async () => `Temizlendi: ${summary(await send<Record<string, number>>("POST", "/api/privacy/purge", {}))}.`, "Temizlenemedi.")}>Şimdi temizle</button>
        </div>
        <p className="hint">
          Süresi dolan mail içeriği, giden mail metni, görüşme ve kapanmış talep kayıtları her gün kendiliğinden silinir (çalıştırıcı açıkken).
          Sayılar ve durumlar anonim istatistik olarak kalır. Açık (kapanmamış) talepler iş gereği silinmez.
          {p.last_purge && <> Son temizlik: {p.last_purge}.</>}
        </p>
      </div>

      <h2>Müşteri hafızası ne kadar süre tutulsun?</h2>
      <div className="card">
        <div className="actions" style={{ marginTop: 0 }}>
          <label htmlFor="memdays" style={{ margin: 0, alignSelf: "center" }}>Hafıza süresi (gün)</label>
          <input id="memdays" type="number" min={1} max={3650} value={memDays} onChange={(e) => setMemDays(Number(e.target.value))} style={{ maxWidth: 120 }} />
          <button className="primary" disabled={busy || memDays === p.memory_days}
                  onClick={() => run(async () => { await send("PUT", "/api/privacy/memory-days", { days: memDays }); return "Hafıza süresi kaydedildi."; }, "Süre 1-3650 gün olmalı.")}>Kaydet</button>
        </div>
        <p className="hint">
          Hafıza, her gönderici için kısa bir kayıttır: ilk ve son yazış tarihi, mail sayısı, konular, sözü geçen ürün kodları ve talep numaraları.
          Mail ya da cevap metni içermez ve müşteriye giden cevabı değiştirmez; yalnız size gösterilir. Son yazıştan bu kadar gün geçince kayıt silinir.
          Mail içeriğinin saklama süresini uzatmaz. Bir göndericiyi silerseniz hafızası da silinir.
        </p>
      </div>

      <h2>Bir müşterinin verisini silin</h2>
      <form className="card" onSubmit={forget}>
        <div className="actions" style={{ marginTop: 0 }}>
          <input name="email" type="email" required placeholder="musteri@firma.com" aria-label="Silinecek e-posta adresi" style={{ maxWidth: 360 }} />
          <button type="submit" className="danger" disabled={busy}>Bu adresin tüm kayıtlarını sil</button>
        </div>
        <p className="hint">
          Bu adrese ait mailler, taslaklar, planlı cevaplar, görüşme, talep ve atama kayıtları silinir; bekleyen otomatik cevap iptal olur.
          Adres kayda yazılmaz, yalnız geri yüklemede silinen veri geri gelmesin diye tuzlu özeti saklanır ({p.tombstones} kayıt).
          Yedek dosyaları bu işlemden etkilenmez; yedeklerin ömrünü saklama süresinden kısa tutun.
        </p>
      </form>
    </>
  );
}
