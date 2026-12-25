"use client";

import { useCallback, useEffect, useState } from "react";
import { api, AuditRow, Counts, OutboxRow, send, Unauthorized } from "@/lib/api";

const ACTION_LABEL: Record<string, string> = {
  "outbox.approve": "Taslak onaylandı", "outbox.discard": "Taslak silindi", "outbox.cancel": "Otomatik cevap iptal edildi",
  "request.status": "Talep durumu değişti", "catalog.upload": "Katalog dosyası yüklendi", "catalog.apply": "Yeni katalog uygulandı",
  "catalog.rollback": "Katalog geri alındı", "catalog.maintenance": "Güncelleniyor kipi değişti",
  "catalog.checked": "Fiyatlar kontrol edildi", "catalog.item": "Katalog kaydı düzenlendi",
  "settings.provider": "Sağlayıcı/model değişti", "settings.key": "API anahtarı değişti", "settings.test": "Bağlantı denendi",
  "claim.assign": "Sorumlu değişti", "conversation.takeover": "Görüşme devralındı", "conversation.giveback": "Görüşme asistana verildi",
  "user.create": "Kullanıcı eklendi", "user.role": "Rol değişti", "user.active": "Kullanıcı durumu değişti",
  "user.reset": "Parola sıfırlandı", "user.password": "Parola değiştirildi",
  "privacy.retention": "Saklama süresi değişti", "privacy.purge": "Süresi dolanlar temizlendi", "privacy.forget": "Gönderici verisi silindi",
  "settings.oauth": "OAuth ayarı değişti", "settings.oauth_connect": "OAuth bağlantısı",
  "settings.mailbox": "Mail kutusu değişti", "settings.mailbox_test": "Mail kutusu denendi",
  "settings.webhook": "Webhook değişti", "settings.webhook_test": "Webhook denendi",
  "pricing.set": "Model fiyatı girildi", "pricing.remove": "Model fiyatı silindi",
};

type State = { counts: Counts; pending: OutboxRow[]; failed: OutboxRow[]; audit: AuditRow[] };

export default function QueuePage() {
  const [state, setState] = useState<State | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      const [counts, pending, failed, audit] = await Promise.all([
        api<Counts>("/api/queue"),
        api<OutboxRow[]>("/api/outbox?status=pending"),
        api<OutboxRow[]>("/api/outbox?status=failed"),
        api<AuditRow[]>("/api/audit?limit=10"),
      ]);
      setState({ counts, pending, failed, audit });
    } catch (e) {
      if (e instanceof Unauthorized) window.location.href = "/login";
      else setError("Veriler alınamadı.");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function act(id: number, action: "approve" | "discard" | "cancel") {
    setBusy(id);
    setError("");
    try {
      await send("POST", `/api/outbox/${id}/${action}`, {});
      await load();
    } catch {
      setError("İşlem yapılamadı: kayıt bu sırada değişmiş olabilir, liste yenilendi.");
      await load();
    }
    setBusy(null);
  }

  if (!state) return error ? <p className="error" role="alert">{error}</p> : <p>Yükleniyor…</p>;
  const drafts = state.pending.filter((e) => e.kind === "draft");
  const scheduled = state.pending.filter((e) => e.kind === "auto");

  return (
    <>
      <h1>Kuyruk</h1>
      <section className="cards" aria-label="Gelen mail kuyruğu">
        <div className="card"><div className="label">Sırada</div><div className="value">{state.counts.queued}</div></div>
        <div className="card"><div className="label">İşleniyor</div><div className="value">{state.counts.processing}</div></div>
        <div className="card"><div className="label">Tamamlandı</div><div className="value">{state.counts.done}</div></div>
        <div className={`card${state.counts.failed ? " alert" : ""}`}><div className="label">Başarısız</div><div className="value">{state.counts.failed}</div></div>
      </section>
      {error && <p className="error" role="alert">{error}</p>}

      <h2>Onay bekleyen taslaklar</h2>
      {drafts.length === 0 ? <p className="empty">Onay bekleyen taslak yok.</p> : drafts.map((e) => (
        <div className="card" key={e.id} style={{ marginBottom: "var(--space-3)" }}>
          <div><strong>{e.to}</strong> — {e.subject}</div>
          <div className="hint">{e.reasons.length ? `Neden: ${e.reasons.join("; ")}` : "Taslak"}</div>
          <details><summary>Metni göster</summary><pre className="mailbody">{e.body}</pre></details>
          <div className="actions">
            <button className="primary" disabled={busy === e.id} onClick={() => act(e.id, "approve")}>Onayla ve gönder</button>
            <button disabled={busy === e.id} onClick={() => act(e.id, "discard")}>Sil</button>
          </div>
        </div>
      ))}

      <h2>Gönderimi bekleyen otomatik cevaplar</h2>
      {scheduled.length === 0 ? <p className="empty">Bekleyen otomatik cevap yok.</p> : (
        <table>
          <thead><tr><th>Alıcı</th><th>Konu</th><th>Gönderim</th><th></th></tr></thead>
          <tbody>
            {scheduled.map((e) => (
              <tr key={e.id}>
                <td>{e.to}</td><td>{e.subject}</td>
                <td>{new Date(e.send_at * 1000).toLocaleString("tr-TR")}</td>
                <td><button disabled={busy === e.id} onClick={() => act(e.id, "cancel")}>İptal</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h2>Başarısız gönderimler</h2>
      {state.failed.length === 0 ? <p className="empty">Başarısız gönderim yok.</p> : (
        <table>
          <thead><tr><th>Alıcı</th><th>Konu</th><th>Deneme</th><th>Hata</th></tr></thead>
          <tbody>
            {state.failed.map((e) => (
              <tr key={e.id}><td>{e.to}</td><td>{e.subject}</td><td>{e.attempts}</td><td>{e.last_error}</td></tr>
            ))}
          </tbody>
        </table>
      )}

      <h2>Son işlemler</h2>
      {state.audit.length === 0 ? <p className="empty">Henüz işlem yok.</p> : (
        <table>
          <thead><tr><th>Zaman</th><th>Kim</th><th>İşlem</th><th>Değişiklik</th></tr></thead>
          <tbody>
            {state.audit.map((a) => (
              <tr key={a.id}>
                <td>{new Date(a.at * 1000).toLocaleString("tr-TR")}</td><td>{a.actor}</td>
                <td>{ACTION_LABEL[a.action] ?? a.action}</td>
                <td>{a.old || a.new ? `${a.old || "-"} → ${a.new || "-"}` : "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
