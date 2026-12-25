"use client";

import { useEffect, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { send, Settings } from "@/lib/api";
import { useSettings } from "@/lib/useSettings";

const PRESETS: Record<string, { label: string; imap_host: string; imap_port: number; smtp_host: string; smtp_port: number; help: string }> = {
  gmail: { label: "Gmail", imap_host: "imap.gmail.com", imap_port: 993, smtp_host: "smtp.gmail.com", smtp_port: 465,
    help: "Google Hesabı > Güvenlik > 2 adımlı doğrulamayı açın > \"Uygulama şifreleri\" bölümünden 16 haneli bir şifre üretin. Normal Gmail parolanız çalışmaz." },
  outlook: { label: "Outlook / Microsoft 365", imap_host: "outlook.office365.com", imap_port: 993, smtp_host: "smtp.office365.com", smtp_port: 587,
    help: "Microsoft 365'te kutu için \"Authenticated SMTP\" açık olmalı; çoğu kurumsal hesapta OAuth gerekir (aşağıdaki ileri yöntem)." },
  icloud: { label: "iCloud", imap_host: "imap.mail.me.com", imap_port: 993, smtp_host: "smtp.mail.me.com", smtp_port: 587,
    help: "appleid.apple.com > Oturum Açma ve Güvenlik > Uygulamaya özel parolalar bölümünden parola üretin." },
  yahoo: { label: "Yahoo", imap_host: "imap.mail.yahoo.com", imap_port: 993, smtp_host: "smtp.mail.yahoo.com", smtp_port: 465,
    help: "Yahoo hesap güvenliği ekranından \"uygulama parolası\" üretin." },
  other: { label: "Başka bir sağlayıcı", imap_host: "", imap_port: 993, smtp_host: "", smtp_port: 465,
    help: "Sunucu adlarını mail sağlayıcınızın (hosting firmanızın) yardım sayfasında \"IMAP/SMTP ayarları\" başlığı altında bulursunuz." },
};

function guess(host: string): string {
  return Object.entries(PRESETS).find(([, p]) => p.imap_host && p.imap_host === host)?.[0] ?? (host ? "other" : "");
}

export default function MailSettings() {
  const hook = useSettings();
  const { s } = hook;
  if (!s) return hook.error ? <Notice kind="error">{hook.error}</Notice> : <Loading />;
  return <Form s={s} hook={hook} />;
}

function Form({ s, hook }: { s: Settings; hook: ReturnType<typeof useSettings> }) {
  const { run, busy, setBusy, message, setMessage, error, setError, load } = hook;
  const v = s.mailbox.values;
  const [preset, setPreset] = useState(() => guess(String(v?.imap_host ?? "")));
  const [f, setF] = useState({
    company_name: s.company_name, imap_host: String(v?.imap_host ?? ""), imap_port: Number(v?.imap_port ?? 993),
    smtp_host: String(v?.smtp_host ?? ""), smtp_port: Number(v?.smtp_port ?? 465), username: String(v?.username ?? ""),
    password: "", from_address: String(v?.from_address ?? ""), from_name: String(v?.from_name ?? ""), folder: String(v?.folder ?? "INBOX"),
  });
  useEffect(() => { setF((x) => ({ ...x, company_name: x.company_name || s.company_name })); }, [s.company_name]);
  const set = (k: keyof typeof f, val: string | number) => setF((x) => ({ ...x, [k]: val }));
  function choose(id: string) {
    setPreset(id);
    const p = PRESETS[id];
    setF((x) => ({ ...x, imap_host: p.imap_host || x.imap_host, imap_port: p.imap_port, smtp_host: p.smtp_host || x.smtp_host, smtp_port: p.smtp_port }));
  }
  const connected = Boolean((v && s.mailbox.password_set) || s.oauth.connected);

  return (
    <>
      <PageHead back={{ href: "/ayarlar", label: "Ayarlar" }} title="Mail kutusu"
        lead="Müşterilerin yazdığı adres. Asistan bu kutunun gelen mailini okur, cevapları bu adresten gönderir." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      {connected && <Notice kind="ok" title="Mail kutusu bağlı">{s.mailbox.last ? `Son deneme: ${s.mailbox.last}` : "Değiştirmek için aşağıdaki formu kullanın."}</Notice>}
      <Notice kind="info" title="Önemli">Asistan bu kutudaki <strong>okunmamış tüm mailleri</strong> işler ve okundu yapar. Kişisel yazışmalarınızın olduğu bir adresi değil, yalnız müşteri maili alan ayrı bir adresi bağlayın.</Notice>

      <form onSubmit={(e) => {
        e.preventDefault();
        void run(() => send("PUT", "/api/settings/mailbox", { ...f, imap_port: Number(f.imap_port), smtp_port: Number(f.smtp_port) }).then(() => set("password", "")),
                 "Mail kutusu kaydedildi (parola şifreli). Şimdi \"Bağlantıyı dene\" ile doğrulayın.");
      }}>
        <h2>1. Firmanız</h2>
        <div className="card">
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="company_name">Firma adı</label>
            <input id="company_name" value={f.company_name} onChange={(e) => set("company_name", e.target.value)} required />
            <p className="help">Müşteriye giden cevapların imzasında bu ad görünür.</p>
          </div>
        </div>

        <h2>2. Mail sağlayıcınız</h2>
        <div className="card">
          <div className="preset" role="group" aria-label="Mail sağlayıcısı">
            {Object.entries(PRESETS).map(([id, p]) => (
              <button key={id} type="button" className={`small${preset === id ? " primary" : ""}`} aria-pressed={preset === id} onClick={() => choose(id)}>{p.label}</button>
            ))}
          </div>
          {preset && <p className="help" style={{ marginTop: 12 }}>{PRESETS[preset].help}</p>}
        </div>

        <h2>3. Hesap bilgileri</h2>
        <div className="card">
          <div className="formgrid">
            <div className="field"><label htmlFor="username">E-posta adresi</label>
              <input id="username" type="email" autoComplete="off" value={f.username} onChange={(e) => set("username", e.target.value)} required placeholder="destek@firmaniz.com" /></div>
            <div className="field"><label htmlFor="password">Uygulama şifresi</label>
              <input id="password" type="password" autoComplete="new-password" value={f.password} onChange={(e) => set("password", e.target.value)}
                     required={!s.mailbox.password_set} placeholder={s.mailbox.password_set ? "kayıtlı; değiştirmek için yazın" : ""} />
              <p className="help">Hesabınızın normal parolası değil, sağlayıcıdan ürettiğiniz uygulama şifresi.</p></div>
          </div>
          <details>
            <summary>Sunucu ayrıntıları ve gelişmiş seçenekler</summary>
            <div className="formgrid" style={{ marginTop: 12 }}>
              <div className="field"><label htmlFor="imap_host">Gelen mail sunucusu (IMAP)</label>
                <input id="imap_host" value={f.imap_host} onChange={(e) => set("imap_host", e.target.value)} placeholder="imap.firmaniz.com" required /></div>
              <div className="field"><label htmlFor="imap_port">IMAP portu</label>
                <input id="imap_port" type="number" value={f.imap_port} onChange={(e) => set("imap_port", e.target.value)} required />
                <p className="help">Genelde 993 (şifreli).</p></div>
              <div className="field"><label htmlFor="smtp_host">Giden mail sunucusu (SMTP)</label>
                <input id="smtp_host" value={f.smtp_host} onChange={(e) => set("smtp_host", e.target.value)} placeholder="smtp.firmaniz.com" required /></div>
              <div className="field"><label htmlFor="smtp_port">SMTP portu</label>
                <input id="smtp_port" type="number" value={f.smtp_port} onChange={(e) => set("smtp_port", e.target.value)} required />
                <p className="help">465 veya 587. Bağlantı her zaman şifreli kurulur.</p></div>
              <div className="field"><label htmlFor="from_address">Gönderen adresi</label>
                <input id="from_address" type="email" value={f.from_address} onChange={(e) => set("from_address", e.target.value)} />
                <p className="help">Boşsa e-posta adresi kullanılır.</p></div>
              <div className="field"><label htmlFor="from_name">Gönderen adı</label>
                <input id="from_name" value={f.from_name} onChange={(e) => set("from_name", e.target.value)} placeholder="Firma Satış Ekibi" /></div>
              <div className="field"><label htmlFor="folder">Gelen klasörü</label>
                <input id="folder" value={f.folder} onChange={(e) => set("folder", e.target.value)} /></div>
            </div>
          </details>
        </div>

        <div className="actions">
          <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>Kaydet</button>
          {v && <>
            <button type="button" disabled={busy} onClick={async () => {
              setBusy(true); setError(""); setMessage("");
              try { const r = await send<{ ok: boolean; message: string }>("POST", "/api/settings/mailbox/test", {}); (r.ok ? setMessage : setError)(r.ok ? `Bağlantı çalışıyor. ${r.message}` : r.message); await load(); }
              catch { setError("Deneme yapılamadı."); }
              setBusy(false);
            }}>Bağlantıyı dene</button>
            <button type="button" className="danger" disabled={busy} onClick={() => confirm("Mail kutusu bilgileri silinsin mi? Asistan yeniden bağlanana kadar mail işlemez.") && run(() => send("DELETE", "/api/settings/mailbox", {}), "Mail kutusu silindi.")}>Bilgileri sil</button>
          </>}
        </div>
        <p className="help">&quot;Bağlantıyı dene&quot; yalnız oturum açar; mail okumaz ve göndermez.</p>
      </form>

      <OAuthBox s={s} hook={hook} />
    </>
  );
}

function OAuthBox({ s, hook }: { s: Settings; hook: ReturnType<typeof useSettings> }) {
  const { run, busy, setBusy, setError } = hook;
  return (
    <details className="card" style={{ marginTop: 32 }} open={Boolean(s.oauth.values)}>
      <summary><strong>İleri yöntem: Google veya Microsoft ile izin vererek bağlan (OAuth)</strong></summary>
      <p className="help" style={{ marginTop: 12 }}>Uygulama şifresi kullanamıyorsanız (çoğu kurumsal hesap). Google Cloud veya Microsoft Entra&apos;da bir uygulama oluşturmak gerekir; teknik bilgi ister.</p>
      <form onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        void run(() => send("PUT", "/api/settings/oauth", Object.fromEntries(f.entries())), "OAuth ayarları kaydedildi. Şimdi \"İzin ver ve bağlan\" deyin.");
      }}>
        <div className="formgrid">
          <div className="field"><label htmlFor="o_provider">Sağlayıcı</label>
            <select id="o_provider" name="provider" defaultValue={s.oauth.values?.provider ?? "google"}>
              {s.oauth.providers.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
            </select></div>
          <div className="field"><label htmlFor="o_user">E-posta adresi</label>
            <input id="o_user" name="username" defaultValue={String(s.mailbox.values?.username ?? "")} placeholder="satis@firma.com" required /></div>
          <div className="field"><label htmlFor="o_client">İstemci kimliği (client id)</label>
            <input id="o_client" name="client_id" autoComplete="off" defaultValue={s.oauth.values?.client_id ?? ""} required /></div>
          <div className="field"><label htmlFor="o_secret">İstemci sırrı (client secret)</label>
            <input id="o_secret" name="client_secret" type="password" autoComplete="new-password" required={!s.oauth.client_secret_set}
                   placeholder={s.oauth.client_secret_set ? "kayıtlı; değiştirmek için yazın" : ""} /></div>
          <div className="field"><label htmlFor="o_tenant">Microsoft kiracı kimliği</label>
            <input id="o_tenant" name="tenant" defaultValue={s.oauth.values?.tenant ?? ""} placeholder="boşsa organizations" />
            <p className="help">Yalnız Microsoft için.</p></div>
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
          {s.oauth.connected && <span className="badge ok">bağlı</span>}
        </div>
        <p className="help">
          Sağlayıcının konsolunda yönlendirme adresi olarak <code>{(s.oauth.values?.public_url ?? "https://panel.firma.com")}/api/oauth/callback</code> girin.
          Google için &quot;https://mail.google.com/&quot; kapsamı, Microsoft için IMAP.AccessAsUser.All ve SMTP.Send izinleri gerekir. Parola kaydedilmez; yenileme jetonu şifreli saklanır.
        </p>
      </form>
    </details>
  );
}
