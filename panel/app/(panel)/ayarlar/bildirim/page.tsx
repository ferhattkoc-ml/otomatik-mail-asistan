"use client";

import { Loading, Notice, PageHead } from "@/components/ui";
import { send } from "@/lib/api";
import { useSettings } from "@/lib/useSettings";

export default function NotificationSettings() {
  const { s, run, busy, setBusy, message, setMessage, error, setError } = useSettings();
  if (!s) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  return (
    <>
      <PageHead back={{ href: "/ayarlar", label: "Ayarlar" }} title="Bildirimler (isteğe bağlı)"
        lead="Yeni müşteri talebi veya bir sorun olduğunda Slack gibi bir yere kısa bir mesaj gönderilir. Kullanmazsanız panelin sol menüsündeki Bildirimler sayfasına bakmanız yeterli." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      <form className="card" onSubmit={(e) => {
        e.preventDefault();
        const form = e.currentTarget;
        const url = String(new FormData(form).get("url") ?? "").trim();
        void run(async () => { await send("PUT", "/api/settings/webhook", { url }); form.reset(); }, "Webhook adresi şifreli kaydedildi. \"Deneme mesajı gönder\" ile doğrulayın.");
      }}>
        <p>{s.webhook.set ? <>Bağlı: <strong>{s.webhook.host}</strong>{s.webhook.last && <span className="hint"> — son gönderim: {s.webhook.last}</span>}</> : "Henüz bağlı değil."}</p>
        <div className="field">
          <label htmlFor="url">Webhook adresi</label>
          <input id="url" name="url" type="password" autoComplete="off" required disabled={!s.secrets.ready} placeholder="https://hooks.slack.com/services/…" />
          <p className="help">Slack&apos;te &quot;Incoming Webhook&quot; oluşturup adresi yapıştırın. Yalnız https adresleri kabul edilir. Mesajda müşteri adı, adres veya mail metni olmaz; yalnız sayılar gider.</p>
        </div>
        <div className="actions" style={{ marginTop: 0 }}>
          <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>{s.webhook.set ? "Değiştir" : "Kaydet"}</button>
          {s.webhook.set && <>
            <button type="button" disabled={busy} onClick={async () => {
              setBusy(true); setError(""); setMessage("");
              try { const r = await send<{ ok: boolean; message: string }>("POST", "/api/settings/webhook/test", {}); (r.ok ? setMessage : setError)(r.ok ? "Deneme mesajı gönderildi." : `Webhook yanıt vermedi: ${r.message}`); }
              catch { setError("Deneme yapılamadı."); }
              setBusy(false);
            }}>Deneme mesajı gönder</button>
            <button type="button" className="danger" disabled={busy} onClick={() => run(() => send("DELETE", "/api/settings/webhook", {}), "Webhook silindi.")}>Sil</button>
          </>}
        </div>
      </form>
      <p className="help" style={{ marginTop: 16 }}>Mesajlar <code>posta bildir</code> komutuyla (ya da çalıştırıcı açıkken kendiliğinden) gider.</p>
    </>
  );
}
