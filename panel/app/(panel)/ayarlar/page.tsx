"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, send, Settings, Unauthorized } from "@/lib/api";

export default function SettingsPage() {
  const [s, setS] = useState<Settings | null>(null);
  const [model, setModel] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const st = await api<Settings>("/api/settings");
      setS(st); setModel(st.model);
    } catch (e) {
      if (e instanceof Unauthorized) window.location.href = "/login";
      else setError("Ayarlar alınamadı.");
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true); setError(""); setMessage("");
    try { await action(); setMessage(done); await load(); }
    catch { setError("İşlem yapılamadı. Girdileri kontrol edin."); }
    setBusy(false);
  }

  async function test() {
    setBusy(true); setError(""); setMessage("");
    try {
      const r = await send<{ ok: boolean; message: string }>("POST", "/api/settings/test", {});
      if (r.ok) setMessage(r.message); else setError(`Bağlantı kurulamadı: ${r.message}`);
    } catch { setError("Bağlantı denenemedi: seçili sağlayıcı için anahtar girilmemiş olabilir."); }
    setBusy(false);
  }

  function saveKey(e: FormEvent<HTMLFormElement>, provider: string) {
    e.preventDefault();
    const form = e.currentTarget;
    const key = String(new FormData(form).get("key") ?? "");
    void run(async () => { await send("PUT", `/api/settings/key/${provider}`, { api_key: key }); form.reset(); },
             "API anahtarı şifrelenip kaydedildi.");
  }

  if (!s) return error ? <p className="error" role="alert">{error}</p> : <p>Yükleniyor…</p>;
  const current = s.providers.find((p) => p.id === s.provider);

  return (
    <>
      <h1>Ayarlar</h1>
      {message && <p className="ok" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}

      <h2>Otomatik gönderim</h2>
      <div className={`card${s.auto_send.enabled ? "" : " alert"}`}>
        <div className="value" style={{ fontSize: 20 }}>{s.auto_send.enabled ? "Açık" : "Kapalı"}</div>
        <div className="hint">
          {s.auto_send.enabled
            ? `Cevaplar ${Math.round(s.auto_send.delay_seconds / 60)} dakika iptal penceresinden sonra kendiliğinden gider.`
            : "Cevapların hepsi taslak olarak onay bekler."} {s.auto_send.note}.
        </div>
      </div>

      <h2>Bildirim webhook'u</h2>
      <form className="card" onSubmit={(e) => {
        e.preventDefault();
        const form = e.currentTarget;
        const url = String(new FormData(form).get("url") ?? "");
        void run(async () => { await send("PUT", "/api/settings/webhook", { url }); form.reset(); }, "Webhook adresi şifreli kaydedildi.");
      }}>
        <div>
          {s.webhook.set ? <>Bağlı: <strong>{s.webhook.host}</strong>{s.webhook.last && <span className="hint"> — son gönderim: {s.webhook.last}</span>}</> : "Girilmemiş"}
        </div>
        <div className="actions">
          <input name="url" type="password" autoComplete="off" aria-label="Webhook adresi" placeholder="https://hooks.slack.com/services/…"
                 style={{ maxWidth: 420 }} disabled={!s.secrets.ready} required />
          <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>{s.webhook.set ? "Değiştir" : "Kaydet"}</button>
          {s.webhook.set && <>
            <button type="button" disabled={busy} onClick={async () => {
              setBusy(true); setError(""); setMessage("");
              try { const r = await send<{ ok: boolean; message: string }>("POST", "/api/settings/webhook/test", {}); (r.ok ? setMessage : setError)(r.ok ? "Deneme mesajı gönderildi." : `Webhook yanıt vermedi: ${r.message}`); }
              catch { setError("Deneme yapılamadı."); }
              setBusy(false);
            }}>Dene</button>
            <button type="button" disabled={busy} onClick={() => run(() => send("DELETE", "/api/settings/webhook", {}), "Webhook silindi.")}>Sil</button>
          </>}
        </div>
        <p className="hint">
          Yeni talep, onay bekleyen taslak, devir, başarısız gönderim ve uzun süre bekleyen talep için tek satırlık özet gider (Slack ve benzeri araçlarla uyumlu).
          Mesajda ad, adres veya mail metni olmaz, yalnız sayılar. Mesajları <code>posta bildir</code> komutu gönderir; zamanlayıcıdan (örn. dakikada bir) çalıştırın.
          Yalnız https adresleri kabul edilir.
        </p>
      </form>

      <h2>Model sağlayıcısı</h2>
      {!s.secrets.ready && (
        <p className="warn" role="status">
          API anahtarı saklanamıyor: {s.secrets.problem}. Kurulumda üretilen ana anahtarı sunucu ortamına verin.
        </p>
      )}
      <div className="card">
        <div className="formgrid">
          <div className="field">
            <label htmlFor="prov">Sağlayıcı</label>
            <select id="prov" value={s.provider} disabled={busy}
                    onChange={(e) => {
                      const p = s.providers.find((x) => x.id === e.target.value)!;
                      void run(() => send("PUT", "/api/settings/provider", { provider: p.id, model: p.default_model }), "Sağlayıcı değiştirildi.");
                    }}>
              {s.providers.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor="model">Model adı</label>
            <input id="model" value={model} onChange={(e) => setModel(e.target.value)} />
          </div>
        </div>
        <div className="actions" style={{ marginTop: 0 }}>
          <button disabled={busy || model === s.model || !model.trim()}
                  onClick={() => run(() => send("PUT", "/api/settings/provider", { provider: s.provider, model: model.trim() }), "Model kaydedildi.")}>
            Modeli kaydet
          </button>
          <button className="primary" disabled={busy || !current?.key_set} onClick={test}>Bağlantıyı dene</button>
        </div>
        <p className="hint">Bağlantı denemesi çok küçük bir istektir ("Yalnızca OK yaz."); müşteri verisi gönderilmez.</p>
      </div>

      <h2>API anahtarları</h2>
      <p className="hint">Anahtarlar şifreli saklanır, ekranda yalnız son 4 hanesi görünür. Değiştirmek için yenisini girip kaydedin.</p>
      {s.providers.map((p) => (
        <form key={p.id} className="card" style={{ marginBottom: "var(--space-3)" }} onSubmit={(e) => saveKey(e, p.id)}>
          <div><strong>{p.label}</strong> {p.id === s.provider && <span className="badge">seçili</span>}{" "}
            {p.key_set ? <span className="badge">…{p.key_last4}</span> : <span className="badge">girilmemiş</span>}</div>
          <div className="actions">
            <input name="key" type="password" autoComplete="off" aria-label={`${p.label} API anahtarı`} placeholder="yeni anahtar"
                   style={{ maxWidth: 360 }} disabled={!s.secrets.ready} required />
            <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>{p.key_set ? "Değiştir" : "Kaydet"}</button>
            {p.key_set && <button type="button" disabled={busy}
                                  onClick={() => run(() => send("DELETE", `/api/settings/key/${p.id}`, {}), "Anahtar silindi.")}>Sil</button>}
          </div>
        </form>
      ))}
    </>
  );
}
