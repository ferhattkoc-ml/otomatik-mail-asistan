"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, send, Settings, Unauthorized } from "@/lib/api";

export default function SettingsPage() {
  const [s, setS] = useState<Settings | null>(null);
  const [model, setModel] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [syncKind, setSyncKind] = useState("");
  const [token, setToken] = useState("");

  const load = useCallback(async () => {
    try {
      const st = await api<Settings>("/api/settings");
      setS(st); setModel(st.model);
    } catch (e) {
      if (e instanceof Unauthorized) window.location.href = "/login";
      else setError("Ayarlar alınamadı.");
    }
  }, []);
  useEffect(() => {
    void load();
    const r = new URLSearchParams(window.location.search).get("oauth");  // sağlayıcıdan dönüş sonucu
    if (r === "tamam") setMessage("Bağlandı. Şimdi \"Bağlantıyı dene\" ile doğrulayın.");
    else if (r === "red") setError("İzin verilmedi, bağlantı kurulmadı.");
    else if (r === "hata") setError("Sağlayıcıyla bağlantı kurulamadı. İstemci kimliği/sırrı ve yönlendirme adresini kontrol edip yeniden deneyin.");
  }, [load]);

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
  const sync = s.catalog_sync;
  const kind = syncKind || sync?.config?.kind || "csv_url";
  const KIND_NAMES: Record<string, string> = { csv_url: "CSV adresi (https)", rest: "REST/JSON adresi (https)", db: "Veritabanı (SQLite, salt okunur)", csv_file: "Sunucudaki CSV dosyası", webhook: "Webhook (dış sistem gönderir)" };
  const STATUS: Record<string, string> = { uygulandi: "Uygulandı", degisiklik_yok: "Değişiklik yok", bekliyor: "Onay bekliyor", hata: "Hata" };

  function saveSync(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const get = (k: string) => String(f.get(k) ?? "").trim();
    void run(() => send("PUT", "/api/settings/catalog-sync", {
      kind, location: get("location"), query: get("query"), json_path: get("json_path"), auth_header: get("auth_header"),
      interval_minutes: Number(get("interval") || 60), auto_apply: f.get("auto_apply") === "on",
    }), "Katalog kaynağı kaydedildi.");
  }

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

      <h2>Mail kutusu</h2>
      <form className="card" onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        const body = Object.fromEntries(f.entries());
        void run(() => send("PUT", "/api/settings/mailbox", { ...body, imap_port: Number(body.imap_port), smtp_port: Number(body.smtp_port) }),
                 "Mail kutusu ayarları kaydedildi (parola şifreli).");
      }}>
        <div className="formgrid">
          <div className="field"><label htmlFor="company_name">Firma adı (cevaplarda geçer)</label>
            <input id="company_name" name="company_name" defaultValue={s.company_name} required /></div>
          <div className="field"><label htmlFor="imap_host">IMAP sunucusu</label>
            <input id="imap_host" name="imap_host" defaultValue={String(s.mailbox.values?.imap_host ?? "")} placeholder="imap.firma.com" required /></div>
          <div className="field"><label htmlFor="imap_port">IMAP portu (TLS)</label>
            <input id="imap_port" name="imap_port" type="number" defaultValue={Number(s.mailbox.values?.imap_port ?? 993)} required /></div>
          <div className="field"><label htmlFor="smtp_host">SMTP sunucusu</label>
            <input id="smtp_host" name="smtp_host" defaultValue={String(s.mailbox.values?.smtp_host ?? "")} placeholder="smtp.firma.com" required /></div>
          <div className="field"><label htmlFor="smtp_port">SMTP portu (465 TLS, 587 STARTTLS)</label>
            <input id="smtp_port" name="smtp_port" type="number" defaultValue={Number(s.mailbox.values?.smtp_port ?? 465)} required /></div>
          <div className="field"><label htmlFor="username">Kullanıcı adı</label>
            <input id="username" name="username" autoComplete="off" defaultValue={String(s.mailbox.values?.username ?? "")} required /></div>
          <div className="field"><label htmlFor="password">Parola (uygulama şifresi)</label>
            <input id="password" name="password" type="password" autoComplete="new-password" required={!s.mailbox.password_set}
                   placeholder={s.mailbox.password_set ? "kayıtlı, değiştirmek için yazın" : ""} /></div>
          <div className="field"><label htmlFor="from_address">Gönderen adresi (boşsa kullanıcı adı)</label>
            <input id="from_address" name="from_address" defaultValue={String(s.mailbox.values?.from_address ?? "")} /></div>
          <div className="field"><label htmlFor="from_name">Gönderen adı</label>
            <input id="from_name" name="from_name" defaultValue={String(s.mailbox.values?.from_name ?? "")} /></div>
          <div className="field"><label htmlFor="folder">Gelen klasörü</label>
            <input id="folder" name="folder" defaultValue={String(s.mailbox.values?.folder ?? "INBOX")} /></div>
        </div>
        <div className="actions">
          <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>Kaydet</button>
          {s.mailbox.values && <>
            <button type="button" disabled={busy} onClick={async () => {
              setBusy(true); setError(""); setMessage("");
              try { const r = await send<{ ok: boolean; message: string }>("POST", "/api/settings/mailbox/test", {}); (r.ok ? setMessage : setError)(r.message); await load(); }
              catch { setError("Deneme yapılamadı."); }
              setBusy(false);
            }}>Bağlantıyı dene</button>
            <button type="button" disabled={busy} onClick={() => confirm("Mail kutusu bilgileri silinsin mi?") && run(() => send("DELETE", "/api/settings/mailbox", {}), "Mail kutusu silindi.")}>Sil</button>
          </>}
        </div>
        {s.mailbox.last && <p className="hint">Son deneme: {s.mailbox.last}</p>}
        <p className="hint">
          Bağlantı yalnız şifreli kurulur (TLS/STARTTLS). Gmail ve Microsoft 365 için uygulama şifresi gerekir; OAuth ile bağlantı ayrı bir adımdır.
          Deneme yalnız oturum açar, mail okumaz ve göndermez. Kutudaki kendi gönderdiğiniz mailler işlenmez.
        </p>
      </form>

      <h3>Gmail veya Microsoft 365 ile bağlan (OAuth)</h3>
      <form className="card" onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        void run(() => send("PUT", "/api/settings/oauth", Object.fromEntries(f.entries())), "OAuth ayarları kaydedildi. Şimdi \"İzin ver ve bağlan\" deyin.");
      }}>
        <div className="formgrid">
          <div className="field"><label htmlFor="o_provider">Sağlayıcı</label>
            <select id="o_provider" name="provider" defaultValue={s.oauth.values?.provider ?? "google"}>
              {s.oauth.providers.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
            </select></div>
          <div className="field"><label htmlFor="o_user">Posta kutusu adresi</label>
            <input id="o_user" name="username" defaultValue={String(s.mailbox.values?.username ?? "")} placeholder="satis@firma.com" required /></div>
          <div className="field"><label htmlFor="o_client">İstemci kimliği (client id)</label>
            <input id="o_client" name="client_id" autoComplete="off" defaultValue={s.oauth.values?.client_id ?? ""} required /></div>
          <div className="field"><label htmlFor="o_secret">İstemci sırrı (client secret)</label>
            <input id="o_secret" name="client_secret" type="password" autoComplete="new-password" required={!s.oauth.client_secret_set}
                   placeholder={s.oauth.client_secret_set ? "kayıtlı, değiştirmek için yazın" : ""} /></div>
          <div className="field"><label htmlFor="o_tenant">Microsoft kiracı kimliği (boşsa organizations)</label>
            <input id="o_tenant" name="tenant" defaultValue={s.oauth.values?.tenant ?? ""} placeholder="contoso.onmicrosoft.com" /></div>
          <div className="field"><label htmlFor="o_url">Bu panelin dışarıdan adresi</label>
            <input id="o_url" name="public_url" defaultValue={s.oauth.values?.public_url ?? ""} placeholder="https://panel.firma.com" required /></div>
          <input type="hidden" name="company_name" value={s.company_name} />
        </div>
        <div className="actions">
          <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>Kaydet</button>
          {s.oauth.values && (
            <button type="button" disabled={busy} onClick={async () => {
              setBusy(true); setError("");
              try { const r = await send<{ url: string }>("POST", "/api/oauth/start", {}); window.location.href = r.url; }
              catch { setError("Bağlantı başlatılamadı."); setBusy(false); }
            }}>{s.oauth.connected ? "Yeniden bağlan" : "İzin ver ve bağlan"}</button>
          )}
          {s.oauth.connected && <span className="badge">bağlı</span>}
        </div>
        <p className="hint">
          Sağlayıcının geliştirici konsolunda (Google Cloud veya Microsoft Entra) bir uygulama oluşturup yönlendirme adresi olarak
          <code> {(s.oauth.values?.public_url ?? "https://panel.firma.com")}/api/oauth/callback </code> girin.
          Google için "https://mail.google.com/" kapsamı, Microsoft için IMAP.AccessAsUser.All ve SMTP.Send izinleri gerekir;
          Microsoft 365'te kutu için "Authenticated SMTP" açık olmalı. Parola kaydedilmez; yenileme jetonu şifreli saklanır.
          Bağlandıktan sonra yukarıdaki "Bağlantıyı dene" ile doğrulayın.
        </p>
      </form>

      {sync && <>
        <h2>Katalog kaynağı</h2>
        <form className="card" onSubmit={saveSync}>
          <label htmlFor="sync-kind">Kaynak türü</label>
          <select id="sync-kind" value={kind} onChange={(e) => setSyncKind(e.target.value)} style={{ maxWidth: 360 }}>
            {sync.kinds.map((k) => <option key={k} value={k}>{KIND_NAMES[k] ?? k}</option>)}
          </select>
          {kind !== "webhook" && <>
            <label htmlFor="sync-loc">{kind === "csv_url" || kind === "rest" ? "Adres" : kind === "db" ? "Veritabanı dosyası" : "Dosya yolu"}</label>
            <input id="sync-loc" name="location" defaultValue={sync.config?.location ?? ""} required style={{ maxWidth: 520 }} />
            {kind === "db" && <>
              <label htmlFor="sync-q">SELECT sorgusu (sütun adları katalog sütunlarıyla aynı olmalı)</label>
              <input id="sync-q" name="query" defaultValue={sync.config?.query ?? ""} required style={{ maxWidth: 520 }} />
            </>}
            {kind === "rest" && <>
              <label htmlFor="sync-jp">Listenin bulunduğu alan (boşsa items/data/results aranır)</label>
              <input id="sync-jp" name="json_path" defaultValue={sync.config?.json_path ?? ""} style={{ maxWidth: 240 }} />
            </>}
            {(kind === "csv_url" || kind === "rest") && <>
              <label htmlFor="sync-auth">Authorization başlığı (isteğe bağlı){sync.auth_set && " — kayıtlı"}</label>
              <input id="sync-auth" name="auth_header" type="password" autoComplete="off" placeholder={sync.auth_set ? "değiştirmek için yenisini girin" : "Bearer …"} style={{ maxWidth: 360 }} disabled={!s.secrets.ready} />
            </>}
            <label htmlFor="sync-int">Kaç dakikada bir (15–10080)</label>
            <input id="sync-int" name="interval" type="number" min={15} max={10080} defaultValue={sync.config?.interval_minutes ?? 60} style={{ maxWidth: 120 }} />
          </>}
          <label style={{ display: "block", marginTop: "var(--space-2)" }}>
            <input type="checkbox" name="auto_apply" defaultChecked={sync.config?.auto_apply ?? false} /> Hatasız ve beklenen boyuttaki katalogu kendiliğinden uygula
          </label>
          <div className="actions">
            <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>Kaydet</button>
            {sync.config && sync.config.kind !== "webhook" && <button type="button" disabled={busy} onClick={() => run(async () => {
              const r = await send<{ status: string; note: string }>("POST", "/api/catalog/sync/run", {});
              if (r.status === "hata") throw new Error(r.note);
            }, "Katalog kaynağı okundu; sonucu aşağıda görün.")}>Şimdi çek</button>}
            {sync.config && <button type="button" disabled={busy} onClick={() => run(() => send("DELETE", "/api/settings/catalog-sync", {}), "Katalog kaynağı silindi.")}>Sil</button>}
          </div>
          {sync.config?.kind === "webhook" || kind === "webhook" ? <div style={{ marginTop: "var(--space-3)" }}>
            <button type="button" disabled={busy || !s.secrets.ready} onClick={async () => {
              if (sync.webhook_token_set && !confirm("Yeni jeton üretilirse eskisi geçersiz olur. Devam edilsin mi?")) return;
              try { const r = await send<{ token: string }>("POST", "/api/settings/catalog-sync/token", {}); setToken(r.token); await load(); } catch { setError("Jeton üretilemedi."); }
            }}>{sync.webhook_token_set ? "Jetonu yenile" : "Jeton üret"}</button>
            {token && <p className="ok" role="status">Jeton (bir daha gösterilmez): <code>{token}</code></p>}
            <p className="hint">Dış sistem katalogu <code>POST /api/catalog/webhook</code> adresine CSV veya JSON olarak gönderir; başlık: <code>Authorization: Bearer &lt;jeton&gt;</code>.</p>
          </div> : null}
          {sync.state && <p className="hint">Son sonuç: <strong>{STATUS[sync.state.status] ?? sync.state.status}</strong> — {sync.state.note}</p>}
          <p className="hint">
            Her yükleme panelle aynı doğrulamadan geçer. Hatalı satır varsa veya kayıt sayısı yarıdan fazla düşerse katalog kendiliğinden uygulanmaz;
            Katalog ekranında inceleyip onaylarsınız. Adres iç ağa/yerel makineye çözülüyorsa bağlanılmaz. Önceki sürüm her zaman geri alınabilir.
          </p>
        </form>
      </>}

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
