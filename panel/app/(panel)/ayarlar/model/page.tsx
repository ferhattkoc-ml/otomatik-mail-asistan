"use client";

import { FormEvent, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { ModelPicker, LiveModel, Pick } from "@/components/ModelPicker";
import { api, send } from "@/lib/api";
import { useSettings } from "@/lib/useSettings";

const KEY_HELP: Record<string, { where: string; url: string }> = {
  anthropic: { where: "console.anthropic.com > API Keys", url: "https://console.anthropic.com/settings/keys" },
  openai: { where: "platform.openai.com > API keys", url: "https://platform.openai.com/api-keys" },
  gemini: { where: "aistudio.google.com > Get API key", url: "https://aistudio.google.com/apikey" },
  groq: { where: "console.groq.com > API Keys", url: "https://console.groq.com/keys" },
  deepseek: { where: "platform.deepseek.com > API keys", url: "https://platform.deepseek.com/api_keys" },
};
const SLOTS: [string, string, string][] = [
  ["default", "Varsayılan model", "Aşağıdaki iki görevde ayrı model seçmezseniz bu kullanılır."],
  ["anlama", "Maili anlama", "Müşterinin ne istediğini ve ürün özelliklerini ayıklar. Her mailde çalışır."],
  ["cila", "Cevap üslubu", "Hazır cevabın dilini düzeltir; rakamlara dokunmaz."],
];

export default function ModelSettings() {
  const { s, run, busy, setBusy, message, setMessage, error, setError } = useSettings();
  const [model, setModel] = useState<string | null>(null);
  const [effort, setEffort] = useState<string | null>(null);
  const [baseUrl, setBaseUrl] = useState<string | null>(null);
  const [layers, setLayers] = useState<Record<string, { provider: string; model: string; effort: string }> | null>(null);
  const [openSlot, setOpenSlot] = useState("default");
  const [live, setLive] = useState<LiveModel[]>([]);
  if (!s) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const current = s.providers.find((p) => p.id === s.provider)!;
  const modelValue = model ?? s.model;
  const effortValue = effort ?? s.effort;
  const urlValue = baseUrl ?? s.base_url;
  const layerValue = layers ?? s.layers;
  const canEffort = current.effort_supported;
  const entries = s.catalog[s.provider] ?? [];
  const slot = (k: string): Pick => (k === "default" ? { model: modelValue, effort: effortValue } : layerValue[k] ?? { provider: "", model: "", effort: "" });
  const setSlot = (k: string, v: Pick) => (k === "default" ? (setModel(v.model), setEffort(v.effort || "off")) : setLayers({ ...layerValue, [k]: { provider: v.provider ?? layerValue[k]?.provider ?? "", model: v.model, effort: v.effort } }));
  async function fetchLive() {
    setBusy(true); setError(""); setMessage("");
    try { const r = await api<{ models: LiveModel[] }>("/api/settings/models/live"); setLive(r.models); setMessage(`${r.models.length} model getirildi.`); }
    catch { setError("Liste alınamadı: anahtarı ve servis adresini kontrol edin."); }
    setBusy(false);
  }

  function saveKey(e: FormEvent<HTMLFormElement>, provider: string) {
    e.preventDefault();
    const form = e.currentTarget;
    const key = String(new FormData(form).get("key") ?? "").trim();
    void run(async () => { await send("PUT", `/api/settings/key/${provider}`, { api_key: key }); form.reset(); },
             "Anahtar şifrelenip kaydedildi. Şimdi \"Bağlantıyı dene\" ile doğrulayın.");
  }
  async function test(provider = "") {
    setBusy(true); setError(""); setMessage("");
    try {
      const r = await send<{ ok: boolean; message: string }>("POST", `/api/settings/test${provider ? `?provider=${provider}` : ""}`, {});
      if (r.ok) setMessage(`Bağlantı çalışıyor. ${r.message}`); else setError(`Bağlantı kurulamadı: ${r.message}`);
    } catch { setError("Bağlantı denenemedi: seçili servis için anahtar girilmemiş olabilir."); }
    setBusy(false);
  }
  const choose = (id: string, def: string) => run(async () => {
    await send("PUT", "/api/settings/provider", { provider: id, model: def, effort: "off" });
    setModel(null); setEffort(null); setBaseUrl(null); setLayers(null); setLive([]);
  }, "Servis değiştirildi. Aşağıdan modeli seçin.");
  const saveModels = () => run(async () => {
    await send("PUT", "/api/settings/provider", { provider: s.provider, model: modelValue.trim(), effort: canEffort ? effortValue : "off", base_url: urlValue.trim() });
    await send("PUT", "/api/settings/layers", { layers: Object.fromEntries(Object.entries(layerValue).map(([k, v]) => [k, { provider: v.provider || "", model: v.model.trim(), effort: (s.providers.find((p) => p.id === (v.provider || s.provider))?.effort_supported ?? false) ? v.effort : "" }])) });
    setModel(null); setEffort(null); setBaseUrl(null); setLayers(null);
  }, "Model ayarları kaydedildi.", "Kaydedilemedi: model adlarında boşluk olmamalı; özel adres https:// ile başlamalı.");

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
              <div className="models grow">Örnek modeller:{p.hint.split(", ").map((h) => <div key={h}><code>{h}</code></div>)}</div>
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
          <button type="button" disabled={busy || !current.key_set} onClick={() => test()}>Bağlantıyı dene</button>
          {current.key_set && <button type="button" className="danger" disabled={busy}
            onClick={() => confirm("Kayıtlı anahtar silinsin mi? Asistan yeni anahtar girilene kadar mailleri anlayamaz.") && run(() => send("DELETE", `/api/settings/key/${s.provider}`, {}), "Anahtar silindi.")}>Anahtarı sil</button>}
        </div>
        <p className="help">&quot;Bağlantıyı dene&quot; çok küçük bir istek atar; müşteri verisi gönderilmez. Önce aşağıdan modeli seçip kaydedin.</p>
      </form>

      <h2>3. Hangi modeller kullanılsın?</h2>
      {s.catalog_updated && <p className="help">Model listesi ve fiyatlar sağlayıcıların resmî sayfalarından {s.catalog_updated} tarihinde güncellendi. Fiyatlar 1 milyon token içindir (girdi / çıktı).</p>}
      <div className="card" style={{ marginBottom: 16 }}>
        {current.custom_url && (
          <div className="field">
            <label htmlFor="url">Servis adresi</label>
            <input id="url" value={urlValue} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://api.ornek.com" />
            <p className="help">OpenAI uyumlu servisin temel adresi (sonunda /v1 olmadan). Yerel makinede çalışan bir model için http://localhost:11434 yazılabilir.</p>
          </div>
        )}
        <p style={{ margin: 0 }}>
          Önce <strong>varsayılan</strong> modeli seçin. İsterseniz iki görevin her birine ayrı model verebilirsiniz; örneğin maili anlamada güçlü, üslupta ucuz bir model.
          Fiyatlar 1 milyon token içindir (girdi / çıktı). Bu işler basit olduğundan en ucuz sınıf genelde yeterlidir.
        </p>
        <div className="actions" style={{ marginBottom: 0 }}>
          <button type="button" disabled={busy || !current.key_set} onClick={fetchLive}>Servisteki güncel modelleri getir</button>
          {live.length > 0 && <span className="help" style={{ alignSelf: "center" }}>{live.length} model getirildi, kartların altında görünür.</span>}
        </div>
        {!current.key_set && <p className="help">Güncel listeyi getirmek için önce yukarıdan anahtarı kaydedin.</p>}
      </div>

      {SLOTS.map(([key, title, what]) => {
        const lp = key === "default" ? s.provider : layerValue[key]?.provider || s.provider;
        const info = s.providers.find((p) => p.id === lp)!;
        const own = lp !== s.provider; // görev, varsayılandan farklı bir servis kullanıyor
        const ents = s.catalog[lp] ?? [];
        const fb: Pick = own ? { model: info.default_model, effort: "off" } : slot("default");
        const box = key === "default" ? undefined : (
          <div className="field" style={{ marginBottom: 14, maxWidth: 520 }}>
            <label htmlFor={`svc-${key}`}>Bu görev hangi servisi kullansın?</label>
            <select id={`svc-${key}`} value={layerValue[key]?.provider ?? ""} onChange={(e) => setLayers({ ...layerValue, [key]: { provider: e.target.value, model: "", effort: "" } })}>
              <option value="">Varsayılanla aynı ({current.label})</option>
              {s.providers.filter((p) => p.id !== s.provider).map((p) => <option key={p.id} value={p.id}>{p.label}{p.key_set ? "" : " (anahtar girilmemiş)"}</option>)}
            </select>
            {own && (
              <div style={{ marginTop: 10 }}>
                <p className="help">{info.label} için ayrı anahtar gerekir. Bu görevin mail içeriği {info.label} servisine gider.</p>
                {!info.key_set && <Notice kind="error">{info.label} anahtarı girilmemiş. Girilene kadar asistan mailleri işlemez.</Notice>}
                <form onSubmit={(e) => saveKey(e, lp)} style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  <input name="key" type="password" autoComplete="off" required disabled={!s.secrets.ready} style={{ flex: "1 1 260px" }} aria-label={`${info.label} API anahtarı`}
                         placeholder={info.key_set ? `kayıtlı (…${info.key_last4}), değiştirmek için yenisini yazın` : `${info.label} anahtarını yapıştırın`} />
                  <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>{info.key_set ? "Değiştir" : "Kaydet"}</button>
                  <button type="button" disabled={busy || !info.key_set} onClick={() => test(lp)}>Bağlantıyı dene</button>
                </form>
                {KEY_HELP[lp] && <p className="help">Anahtarı şuradan alırsınız: <a href={KEY_HELP[lp].url} target="_blank" rel="noreferrer">{KEY_HELP[lp].where}</a>.</p>}
              </div>
            )}
          </div>
        );
        return (
          <ModelPicker key={key} id={`mp-${key}`} title={title} what={what} open={openSlot === key} onToggle={() => setOpenSlot(openSlot === key ? "" : key)}
            value={slot(key)} onChange={(v) => setSlot(key, key === "default" ? v : { ...v, provider: layerValue[key]?.provider ?? "" })}
            entries={ents} live={own ? [] : live} fallback={fb} serviceBox={box}
            isDefault={key === "default"} effortSupported={info.effort_supported}
            defaultLabel={own ? `${ents.find((e) => e.id === info.default_model)?.label ?? info.default_model} (${info.label})` : `${entries.find((e) => e.id === modelValue)?.label ?? modelValue}`} />
        );
      })}
      <div className="actions"><button className="primary" disabled={busy || !modelValue.trim() || (current.custom_url && !urlValue.trim())} onClick={saveModels}>Model ayarlarını kaydet</button></div>
    </>
  );
}
