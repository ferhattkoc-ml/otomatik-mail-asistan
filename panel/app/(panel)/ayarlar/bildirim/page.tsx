"use client";

import { Loading, Notice, PageHead } from "@/components/ui";
import { useEffect, useState } from "react";
import { api, send, Weekly } from "@/lib/api";
import { useSettings } from "@/lib/useSettings";

export default function NotificationSettings() {
  const { s, run, busy, setBusy, message, setMessage, error, setError } = useSettings();
  const [weekly, setWeekly] = useState<Weekly | null>(null);
  useEffect(() => { api<Weekly>("/api/measure/weekly").then(setWeekly).catch(() => setWeekly(null)); }, []);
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
        void run(async () => { await send("PUT", "/api/settings/webhook", { url }); form.reset(); }, "Bildirim adresi şifreli kaydedildi. \"Deneme mesajı gönder\" ile doğrulayın.");
      }}>
        <p>{s.webhook.set ? <>Bağlı: <strong>{s.webhook.host}</strong>{s.webhook.last && <span className="hint"> — son gönderim: {s.webhook.last}</span>}</> : "Henüz bağlı değil."}</p>
        <div className="field">
          <label htmlFor="url">Bildirim adresi</label>
          <input id="url" name="url" type="password" autoComplete="off" required disabled={!s.secrets.ready} placeholder="https://hooks.slack.com/services/…" />
          <p className="help">Slack&apos;te &quot;Incoming Webhook&quot; (gelen mesaj adresi) oluşturup adresi yapıştırın. Yalnız https adresleri kabul edilir. Mesajda müşteri adı, adres veya mail metni olmaz; yalnız sayılar gider.</p>
        </div>
        <div className="actions" style={{ marginTop: 0 }}>
          <button className="primary" type="submit" disabled={busy || !s.secrets.ready}>{s.webhook.set ? "Değiştir" : "Kaydet"}</button>
          {s.webhook.set && <>
            <button type="button" disabled={busy} onClick={async () => {
              setBusy(true); setError(""); setMessage("");
              try { const r = await send<{ ok: boolean; message: string }>("POST", "/api/settings/webhook/test", {}); (r.ok ? setMessage : setError)(r.ok ? "Deneme mesajı gönderildi." : `Bildirim adresi yanıt vermedi: ${r.message}`); }
              catch { setError("Deneme yapılamadı."); }
              setBusy(false);
            }}>Deneme mesajı gönder</button>
            <button type="button" className="danger" disabled={busy} onClick={() => run(() => send("DELETE", "/api/settings/webhook", {}), "Bildirim adresi silindi.")}>Sil</button>
          </>}
        </div>
      </form>
      {s.webhook.set && weekly && (
        <div className="card" style={{ marginTop: 16 }}>
          <label className="check"><input type="checkbox" checked={weekly.enabled} disabled={busy}
            onChange={(e) => run(async () => { await send("PUT", "/api/settings/weekly-summary", { enabled: e.target.checked }); setWeekly({ ...weekly, enabled: e.target.checked }); },
              e.target.checked ? "Haftalık özet açıldı. Her pazartesi geçen haftanın özeti gönderilir." : "Haftalık özet kapatıldı.")} />
            Her hafta geçen haftanın özetini de gönder</label>
          <p className="help">Pazartesi günü, çalıştırıcı açıkken bir kez gider. İçinde yalnız sayılar ve konu adları olur; müşteri adı, adres ya da mail metni olmaz.</p>
        </div>
      )}
      <p className="help" style={{ marginTop: 16 }}>Mesajlar <code>posta bildir</code> komutuyla (ya da çalıştırıcı açıkken kendiliğinden) gider.</p>
    </>
  );
}
