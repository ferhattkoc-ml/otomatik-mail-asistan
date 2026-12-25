"use client";

import { FormEvent, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { send } from "@/lib/api";
import { useSettings } from "@/lib/useSettings";

const KEY_HELP: Record<string, { where: string; url: string }> = {
  anthropic: { where: "console.anthropic.com > API Keys", url: "https://console.anthropic.com/settings/keys" },
  openai: { where: "platform.openai.com > API keys", url: "https://platform.openai.com/api-keys" },
  gemini: { where: "aistudio.google.com > Get API key", url: "https://aistudio.google.com/apikey" },
  groq: { where: "console.groq.com > API Keys", url: "https://console.groq.com/keys" },
  deepseek: { where: "platform.deepseek.com > API keys", url: "https://platform.deepseek.com/api_keys" },
};
const EFFORTS: [string, string][] = [["off", "Kapalı"], ["low", "Düşük"], ["medium", "Orta"], ["high", "Yüksek"]];
const LAYERS: [string, string, string][] = [
  ["anlama", "Maili anlama", "Müşterinin ne istediğini ve ürün özelliklerini ayıklar. Her mailde çalışır."],
  ["cila", "Cevap üslubu", "Hazır cevabın dilini düzeltir; rakamlara dokunmaz."],
];

export default function ModelSettings() {
  const { s, run, busy, setBusy, message, setMessage, error, setError } = useSettings();
  const [model, setModel] = useState<string | null>(null);
  const [effort, setEffort] = useState<string | null>(null);
  const [baseUrl, setBaseUrl] = useState<string | null>(null);
  const [layers, setLayers] = useState<Record<string, { model: string; effort: string }> | null>(null);
  if (!s) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const current = s.providers.find((p) => p.id === s.provider)!;
  const modelValue = model ?? s.model;
  const effortValue = effort ?? s.effort;
  const urlValue = baseUrl ?? s.base_url;
  const layerValue = layers ?? s.layers;
  const canEffort = current.effort_supported;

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
  const choose = (id: string, def: string) => run(async () => {
    await send("PUT", "/api/settings/provider", { provider: id, model: def, effort: "off" });
    setModel(null); setEffort(null); setBaseUrl(null);
  }, "Servis değiştirildi. Model adını aşağıdan kontrol edin.");
  const saveModels = () => run(async () => {
    await send("PUT", "/api/settings/provider", { provider: s.provider, model: modelValue.trim(), effort: canEffort ? effortValue : "off", base_url: urlValue.trim() });
    await send("PUT", "/api/settings/layers", { layers: Object.fromEntries(Object.entries(layerValue).map(([k, v]) => [k, { model: v.model.trim(), effort: canEffort ? v.effort : "" }])) });
    setModel(null); setEffort(null); setBaseUrl(null); setLayers(null);
  }, "Model ayarları kaydedildi.", "Kaydedilemedi: model adlarında boşluk olmamalı; özel adres https:// ile başlamalı.");
  const setLayer = (k: string, patch: Partial<{ model: string; effort: string }>) => setLayers({ ...layerValue, [k]: { ...layerValue[k], ...patch } });

  return (
    <>
      <PageHead back={{ href: "/ayarlar", label: "Ayarlar" }} title="Yapay zekâ servisi"
        lead="Asistan, gelen maili anlamak için bir yapay zekâ servisi kullanır. Servis seçin, anahtarını girin, kullanacağı modelleri belirleyin." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      {!s.secrets.ready && <Notice kind="error" title="Anahtar kaydedilemez">{s.secrets.problem}</Notice>}

      <h2>1. Hangi servisi kullanacaksınız?</h2>
      <div className="hub providers">
        {s.providers.map((p) => {
          const on = p.id === s.provider;
          return (
            <div key={p.id} className="card hubcard" style={on ? { borderColor: "var(--accent)", boxShadow: "0 0 0 1px var(--accent)" } : undefined}>
              <div className="top"><h3>{p.label}</h3>{on && <span className="badge accent">seçili</span>}</div>
              <p>{p.key_set ? `Anahtar kayıtlı (…${p.key_last4})` : "Anahtar girilmemiş"}</p>
              <div className="models grow">{p.custom_url ? "Örnek servisler:" : "Örnek modeller:"}{p.hint.split(", ").map((h) => <div key={h}><code>{h}</code></div>)}</div>
              <div><button className="small" disabled={busy || on} onClick={() => choose(p.id, p.default_model)}>{on ? "Kullanılıyor" : "Bunu kullan"}</button></div>
            </div>
          );
        })}
      </div>

      <h2>2. Anahtarı girin</h2>
      <form className="card" onSubmit={(e) => saveKey(e, s.provider)}>
        <div className="field">
          <label htmlFor="key">{current.label} API anahtarı</label>
          <input id="key" name="key" type="password" autoComplete="off" required disabled={!s.secrets.ready}
                 placeholder={current.key_set ? `kayıtlı (…${current.key_last4}), değiştirmek için yenisini yazın` : "anahtarı buraya yapıştırın"} />
          <p className="help">
            {KEY_HELP[s.provider] ? <>Anahtarı şuradan alırsınız: <a href={KEY_HELP[s.provider].url} target="_blank" rel="noreferrer">{KEY_HELP[s.provider].where}</a>. </> : "Servisin panelinden aldığınız anahtarı yazın. "}
            Şifreli saklanır, ekranda yalnız son 4 hanesi görünür.
          </p>
        </div>
        <div className="actions" style={{ marginTop: 0 }}>
          <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>{current.key_set ? "Anahtarı değiştir" : "Anahtarı kaydet"}</button>
          <button type="button" disabled={busy || !current.key_set} onClick={test}>Bağlantıyı dene</button>
          {current.key_set && <button type="button" className="danger" disabled={busy}
            onClick={() => confirm("Kayıtlı anahtar silinsin mi? Asistan yeni anahtar girilene kadar mailleri anlayamaz.") && run(() => send("DELETE", `/api/settings/key/${s.provider}`, {}), "Anahtar silindi.")}>Anahtarı sil</button>}
        </div>
        <p className="help">&quot;Bağlantıyı dene&quot; çok küçük bir istek atar; müşteri verisi gönderilmez. Önce aşağıdan model adını kaydedin.</p>
      </form>

      <h2>3. Modeller ve düşünme eforu</h2>
      <div className="card">
        {current.custom_url && (
          <div className="field">
            <label htmlFor="url">Servis adresi</label>
            <input id="url" value={urlValue} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://api.ornek.com" />
            <p className="help">OpenAI uyumlu servisin temel adresi (sonunda /v1 olmadan). Yerel makinede çalışan bir model için http://localhost:11434 yazılabilir.</p>
          </div>
        )}
        <div className="layers">
          <div className="head">Görev</div><div className="head">Model adı</div><div className="head">Düşünme eforu</div>

          <div className="what"><strong>Varsayılan</strong><span>Aşağıda boş bırakılan her görev bunu kullanır.</span></div>
          <div className="field"><label htmlFor="m0" className="sr-only">Varsayılan model</label>
            <input id="m0" value={modelValue} onChange={(e) => setModel(e.target.value)} placeholder={current.default_model} /></div>
          <div className="field"><label htmlFor="e0" className="sr-only">Varsayılan efor</label>
            <select id="e0" value={canEffort ? effortValue : "off"} disabled={!canEffort} onChange={(e) => setEffort(e.target.value)}>
              {EFFORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>

          {LAYERS.map(([key, title, what]) => (
            <div key={key} style={{ display: "contents" }}>
              <div className="what"><strong>{title}</strong><span>{what}</span></div>
              <div className="field"><label htmlFor={`m-${key}`} className="sr-only">{title} modeli</label>
                <input id={`m-${key}`} value={layerValue[key]?.model ?? ""} onChange={(e) => setLayer(key, { model: e.target.value })} placeholder={`varsayılan: ${modelValue || current.default_model}`} /></div>
              <div className="field"><label htmlFor={`e-${key}`} className="sr-only">{title} eforu</label>
                <select id={`e-${key}`} value={canEffort ? layerValue[key]?.effort ?? "" : ""} disabled={!canEffort} onChange={(e) => setLayer(key, { effort: e.target.value })}>
                  <option value="">Varsayılan</option>{EFFORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>
            </div>
          ))}
        </div>
        <p className="help" style={{ marginTop: 12 }}>
          Model adını servisin kendi yazımıyla girin (örn. <code>{current.default_model}</code>). Görevlere ayrı model verebilirsiniz: örneğin anlamada güçlü, üslupta ucuz bir model.
          Düşünme eforu, modelin cevap vermeden önce ne kadar &quot;düşündüğüdür&quot;; bu işler basit olduğundan <strong>Kapalı</strong> (en hızlı, en ucuz) önerilir, yükseldikçe maliyet ve süre artar.
          {!canEffort && <> <strong>{current.label}</strong> için efor ayarı kullanılmaz.</>}
        </p>
        <div className="actions"><button className="primary" disabled={busy || !modelValue.trim() || (current.custom_url && !urlValue.trim())} onClick={saveModels}>Model ayarlarını kaydet</button></div>
      </div>
    </>
  );
}
