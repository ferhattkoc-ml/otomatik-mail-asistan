"use client";

import { FormEvent, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { send } from "@/lib/api";
import { useSettings } from "@/lib/useSettings";

const KIND_NAMES: Record<string, string> = { csv_url: "İnternetteki bir CSV dosyası (https adresi)", rest: "Bir programın JSON çıktısı (adres üzerinden)", db: "Sunucudaki bir veritabanı (SQLite)", csv_file: "Sunucudaki bir CSV dosyası", webhook: "Başka bir sistem bize göndersin (otomatik gönderim)" };
const STATUS: Record<string, string> = { uygulandi: "Uygulandı", degisiklik_yok: "Değişiklik yok", bekliyor: "Onayınızı bekliyor", hata: "Hata" };

export default function CatalogSourceSettings() {
  const { s, run, busy, setBusy, message, error, setError, setMessage, load } = useSettings();
  const [kindSel, setKindSel] = useState("");
  const [token, setToken] = useState("");
  if (!s) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const sync = s.catalog_sync;
  if (!sync) return <Notice kind="warn">Katalog yönetimi bu sunucuda kapalı.</Notice>;
  const kind = kindSel || sync.config?.kind || "csv_url";

  function save(e: FormEvent<HTMLFormElement>) {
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
      <PageHead back={{ href: "/ayarlar", label: "Ayarlar" }} title="Katalog kaynağı (isteğe bağlı)"
        lead="Kataloğunuzu her seferinde elle yüklemek yerine, güncel dosyanın bulunduğu yeri bir kez tanıtırsınız; panel belli aralıklarla oradan okur. Kullanmazsanız Katalog sayfasından CSV yüklemeniz yeterli." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      {sync.state && (
        <Notice kind={sync.state.status === "hata" ? "error" : sync.state.status === "bekliyor" ? "warn" : "ok"} title={`Son sonuç: ${STATUS[sync.state.status] ?? sync.state.status}`}>
          {sync.state.note}{sync.state.status === "bekliyor" && <> <a href="/katalog">Katalog sayfasında inceleyin.</a></>}
        </Notice>
      )}
      <form className="card" onSubmit={save}>
        <div className="field">
          <label htmlFor="sync-kind">Katalog nerede duruyor?</label>
          <select id="sync-kind" value={kind} onChange={(e) => setKindSel(e.target.value)}>
            {sync.kinds.map((k) => <option key={k} value={k}>{KIND_NAMES[k] ?? k}</option>)}
          </select>
        </div>
        {kind !== "webhook" && <>
          <div className="field"><label htmlFor="sync-loc">{kind === "csv_url" || kind === "rest" ? "Adres" : kind === "db" ? "Veritabanı dosyasının yolu" : "Dosyanın yolu"}</label>
            <input id="sync-loc" name="location" defaultValue={sync.config?.location ?? ""} required placeholder={kind === "csv_url" || kind === "rest" ? "https://…" : "/veri/katalog.csv"} />
            {(kind === "csv_url" || kind === "rest") && <p className="help">Yalnız https adresleri. İç ağdaki veya bu bilgisayardaki adreslere bağlanılmaz.</p>}</div>
          {kind === "db" && <div className="field"><label htmlFor="sync-q">SELECT sorgusu</label>
            <input id="sync-q" name="query" defaultValue={sync.config?.query ?? ""} required />
            <p className="help">Sütun adları katalogdaki sütunlarla aynı olmalı. Veritabanı yalnız okunur, hiçbir şey değiştirilmez.</p></div>}
          {kind === "rest" && <div className="field"><label htmlFor="sync-jp">Listenin bulunduğu alan</label>
            <input id="sync-jp" name="json_path" defaultValue={sync.config?.json_path ?? ""} />
            <p className="help">Boşsa items, data, results gibi yaygın adlar aranır.</p></div>}
          {(kind === "csv_url" || kind === "rest") && <div className="field"><label htmlFor="sync-auth">Erişim anahtarı (gerekiyorsa){sync.auth_set && " — kayıtlı"}</label>
            <input id="sync-auth" name="auth_header" type="password" autoComplete="off" disabled={!s.secrets.ready} placeholder={sync.auth_set ? "değiştirmek için yenisini yazın" : "Bearer abc123…"} />
            <p className="help">Adres şifre istiyorsa &quot;Authorization&quot; başlığının değeri. Şifreli saklanır.</p></div>}
          <div className="field"><label htmlFor="sync-int">Kaç dakikada bir okunsun?</label>
            <input id="sync-int" name="interval" type="number" min={15} max={10080} defaultValue={sync.config?.interval_minutes ?? 60} style={{ maxWidth: 160 }} />
            <p className="help">15 dakika ile 7 gün arası. Asistan çalıştırıcısı açıkken okunur.</p></div>
        </>}
        <label className="check" style={{ marginTop: 8 }}>
          <input type="checkbox" name="auto_apply" defaultChecked={sync.config?.auto_apply ?? false} />
          <span>Sorunsuz gelen kataloğu kendiliğinden uygula<span className="help" style={{ display: "block" }}>Hatalı satır varsa veya kayıt sayısı yarıdan fazla azalmışsa uygulanmaz; sizin onayınızı bekler.</span></span>
        </label>
        <div className="actions">
          <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>Kaydet</button>
          {sync.config && sync.config.kind !== "webhook" && <button type="button" disabled={busy} onClick={() => run(async () => {
            const r = await send<{ status: string; note: string }>("POST", "/api/catalog/sync/run", {});
            if (r.status === "hata") throw new Error(r.note);
          }, "Kaynak okundu; sonucu yukarıda görün.", "Kaynak okunamadı; ayrıntı yukarıdaki sonuçta.")}>Şimdi oku</button>}
          {sync.config && <button type="button" className="danger" disabled={busy} onClick={() => run(() => send("DELETE", "/api/settings/catalog-sync", {}), "Katalog kaynağı silindi.")}>Kaynağı sil</button>}
        </div>
      </form>

      {kind === "webhook" && (
        <div className="card" style={{ marginTop: 16 }}>
          <h3>Gönderim anahtarı</h3>
          <p>Diğer sisteminiz kataloğu <code>POST /api/catalog/webhook</code> adresine CSV veya JSON olarak gönderir; başlıkta <code>Authorization: Bearer &lt;anahtar&gt;</code> bulunur.</p>
          <button disabled={busy || !s.secrets.ready} onClick={async () => {
            if (sync.webhook_token_set && !confirm("Yeni anahtar üretilirse eskisi geçersiz olur. Devam edilsin mi?")) return;
            setBusy(true); setError(""); setMessage("");
            try { const r = await send<{ token: string }>("POST", "/api/settings/catalog-sync/token", {}); setToken(r.token); await load(); } catch { setError("Anahtar üretilemedi."); }
            setBusy(false);
          }}>{sync.webhook_token_set ? "Anahtarı yenile" : "Anahtar üret"}</button>
          {token && <Notice kind="warn" title="Anahtarı şimdi kopyalayın, bir daha gösterilmez"><code>{token}</code></Notice>}
        </div>
      )}
    </>
  );
}
