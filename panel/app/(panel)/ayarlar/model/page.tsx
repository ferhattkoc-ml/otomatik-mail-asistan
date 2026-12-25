"use client";

import { FormEvent, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { send } from "@/lib/api";
import { useSettings } from "@/lib/useSettings";

const KEY_HELP: Record<string, { where: string; url: string }> = {
  anthropic: { where: "console.anthropic.com > API Keys", url: "https://console.anthropic.com/settings/keys" },
  openai: { where: "platform.openai.com > API keys", url: "https://platform.openai.com/api-keys" },
  gemini: { where: "aistudio.google.com > Get API key", url: "https://aistudio.google.com/apikey" },
};

export default function ModelSettings() {
  const { s, run, busy, setBusy, message, setMessage, error, setError } = useSettings();
  const [model, setModel] = useState<string | null>(null);
  if (!s) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const current = s.providers.find((p) => p.id === s.provider);
  const modelValue = model ?? s.model;

  function saveKey(e: FormEvent<HTMLFormElement>, provider: string) {
    e.preventDefault();
    const form = e.currentTarget;
    const key = String(new FormData(form).get("key") ?? "").trim();
    void run(async () => { await send("PUT", `/api/settings/key/${provider}`, { api_key: key }); form.reset(); },
             "Anahtar şifrelenip kaydedildi. Şimdi \"Bağlantıyı dene\" ile doğrulayın.");
  }
  async function test() {
    setBusy(true); setError(""); setMessage("");
    try {
      const r = await send<{ ok: boolean; message: string }>("POST", "/api/settings/test", {});
      if (r.ok) setMessage(`Bağlantı çalışıyor. ${r.message}`); else setError(`Bağlantı kurulamadı: ${r.message}`);
    } catch { setError("Bağlantı denenemedi: seçili servis için anahtar girilmemiş olabilir."); }
    setBusy(false);
  }

  return (
    <>
      <PageHead back={{ href: "/ayarlar", label: "Ayarlar" }} title="Yapay zekâ servisi"
        lead="Asistan, gelen maili anlamak için bir yapay zekâ servisi kullanır. Servis seçin, o servisten aldığınız anahtarı girin." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      {!s.secrets.ready && <Notice kind="error" title="Anahtar kaydedilemez">{s.secrets.problem}</Notice>}

      <h2>1. Hangi servisi kullanacaksınız?</h2>
      <div className="hub">
        {s.providers.map((p) => (
          <div key={p.id} className={`card hubcard${p.id === s.provider ? " tight" : ""}`} style={p.id === s.provider ? { borderColor: "var(--accent)" } : undefined}>
            <div className="top"><h3>{p.label}</h3>{p.id === s.provider && <span className="badge accent">seçili</span>}</div>
            <p>{p.key_set ? `Anahtar kayıtlı (…${p.key_last4})` : "Anahtar girilmemiş"}</p>
            {p.id !== s.provider && (
              <div><button className="small" disabled={busy}
                onClick={() => run(() => send("PUT", "/api/settings/provider", { provider: p.id, model: p.default_model }), `${p.label} seçildi.`)}>Bunu kullan</button></div>
            )}
          </div>
        ))}
      </div>

      <h2>2. Anahtarı girin</h2>
      <form className="card" onSubmit={(e) => saveKey(e, s.provider)}>
        <div className="field">
          <label htmlFor="key">{current?.label} API anahtarı</label>
          <input id="key" name="key" type="password" autoComplete="off" required disabled={!s.secrets.ready}
                 placeholder={current?.key_set ? `kayıtlı (…${current.key_last4}), değiştirmek için yenisini yazın` : "anahtarı buraya yapıştırın"} />
          <p className="help">
            Anahtarı şuradan alırsınız: <a href={KEY_HELP[s.provider]?.url} target="_blank" rel="noreferrer">{KEY_HELP[s.provider]?.where}</a>.
            Şifreli saklanır, ekranda yalnız son 4 hanesi görünür.
          </p>
        </div>
        <div className="actions" style={{ marginTop: 0 }}>
          <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>{current?.key_set ? "Anahtarı değiştir" : "Anahtarı kaydet"}</button>
          <button type="button" disabled={busy || !current?.key_set} onClick={test}>Bağlantıyı dene</button>
          {current?.key_set && <button type="button" className="danger" disabled={busy}
            onClick={() => confirm("Kayıtlı anahtar silinsin mi? Asistan yeni anahtar girilene kadar mailleri anlayamaz.") && run(() => send("DELETE", `/api/settings/key/${s.provider}`, {}), "Anahtar silindi.")}>Anahtarı sil</button>}
        </div>
        <p className="help">&quot;Bağlantıyı dene&quot; çok küçük bir istek atar; müşteri verisi gönderilmez.</p>
      </form>

      <details className="card" style={{ marginTop: 16 }}>
        <summary>Gelişmiş: model adı</summary>
        <div className="field" style={{ marginTop: 12 }}>
          <label htmlFor="model">Model adı</label>
          <input id="model" value={modelValue} onChange={(e) => setModel(e.target.value)} />
          <p className="help">Ne yaptığınızdan emin değilseniz değiştirmeyin. Varsayılan: {current?.default_model}.</p>
        </div>
        <button disabled={busy || modelValue === s.model || !modelValue.trim()}
                onClick={() => run(() => send("PUT", "/api/settings/provider", { provider: s.provider, model: modelValue.trim() }), "Model kaydedildi.")}>Modeli kaydet</button>
      </details>
    </>
  );
}
