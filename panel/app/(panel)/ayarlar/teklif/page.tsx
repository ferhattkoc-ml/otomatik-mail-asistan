"use client";

import { useEffect, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { api, ApiError, send, Unauthorized } from "@/lib/api";

type QuoteSettings = { validity_days: number; default: number };

export default function QuoteSettingsPage() {
  const [value, setValue] = useState<QuoteSettings | null>(null);
  const [days, setDays] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<QuoteSettings>("/api/quote-settings").then((v) => { setValue(v); setDays(String(v.validity_days)); })
      .catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Teklif ayarları alınamadı."); });
  }, []);

  if (!value) return error ? <Notice kind="error">{error}</Notice> : <Loading />;

  async function save() {
    setBusy(true); setError(""); setMessage("");
    try {
      const v = await send<QuoteSettings>("PUT", "/api/quote-settings", { validity_days: Number(days) });
      setValue(v); setDays(String(v.validity_days)); setMessage("Kaydedildi. Bundan sonra hazırlanan tekliflerde bu süre yazılır.");
    } catch (e) { setError(e instanceof ApiError && e.detail ? e.detail : "Kaydedilemedi. Süre 1 ile 90 gün arasında bir sayı olmalı."); }
    setBusy(false);
  }

  return (
    <>
      <PageHead title="Teklif" back={{ href: "/ayarlar", label: "Ayarlar" }}
        lead="Müşteriye giden teklif metninde yazan geçerlilik süresi. Önceden hazırlanıp onay bekleyen tekliflerin metni değişmez; yeniden hazırlayın." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      <section className="card">
        <label htmlFor="q-days">Teklif geçerlilik süresi (gün)</label>
        <input id="q-days" value={days} inputMode="numeric" style={{ maxWidth: 120 }} onChange={(e) => setDays(e.target.value.replace(/\D/g, ""))} />
        <div className="hint">1 ile 90 arası. Varsayılan {value.default} gündür.</div>
        <div className="actions"><button className="primary" disabled={busy || !days} onClick={save}>Kaydet</button></div>
      </section>
    </>
  );
}
