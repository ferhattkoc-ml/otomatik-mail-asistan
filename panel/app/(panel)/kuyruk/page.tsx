"use client";

import { useCallback, useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, Stat, Table } from "@/components/ui";
import { api, Counts, OutboxRow, send, Unauthorized } from "@/lib/api";

type State = { counts: Counts; pending: OutboxRow[]; failed: OutboxRow[] };

export default function OutboxPage() {
  const [state, setState] = useState<State | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      const [counts, pending, failed] = await Promise.all([api<Counts>("/api/queue"), api<OutboxRow[]>("/api/outbox?status=pending"), api<OutboxRow[]>("/api/outbox?status=failed")]);
      setState({ counts, pending, failed });
    } catch (e) { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Veriler alınamadı."); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function act(id: number, action: "approve" | "discard" | "cancel") {
    setBusy(id); setError("");
    try { await send("POST", `/api/outbox/${id}/${action}`, {}); }
    catch { setError("İşlem yapılamadı: kayıt bu sırada değişmiş olabilir, liste yenilendi."); }
    await load(); setBusy(null);
  }

  if (!state) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const detail = (e: OutboxRow) => (
    <details>
      <summary>Gelen maili ve cevabı göster</summary>
      {e.incoming ? (
        <>
          <div className="hint">Müşterinin yazdığı — {e.incoming.name ? `${e.incoming.name} <${e.incoming.sender}>` : e.incoming.sender}: {e.incoming.subject}</div>
          <pre className="mailbody">{e.incoming.text}</pre>
          {e.incoming.attachments.length > 0 && <div className="hint">Ekler: {e.incoming.attachments.join(", ")}</div>}
        </>
      ) : <div className="hint">Gelen mailin metni bulunamadı (saklama süresi dolmuş olabilir).</div>}
      <div className="hint">Asistanın cevabı</div>
      <pre className="mailbody">{e.body}</pre>
    </details>
  );
  const drafts = state.pending.filter((e) => e.kind === "draft");
  const scheduled = state.pending.filter((e) => e.kind === "auto");
  return (
    <>
      <PageHead title="Giden mailler" lead="Müşterilere giden veya gitmeyi bekleyen cevaplar. Onayınızı bekleyenler en üstte." />
      {error && <Notice kind="error">{error}</Notice>}
      <section className="cards" aria-label="Özet">
        <Stat label="Onayınızı bekleyen" value={drafts.length} alert={drafts.length > 0} hint="gönderilmedi" />
        <Stat label="Gitmeyi bekleyen" value={scheduled.length} hint="iptal edebilirsiniz" />
        <Stat label="Gönderilemeyen" value={state.failed.length} alert={state.failed.length > 0} />
        <Stat label="Sırada bekleyen gelen mail" value={state.counts.queued} hint={`${state.counts.done} mail işlendi`} />
      </section>

      <h2>Onayınızı bekleyen cevaplar</h2>
      {drafts.length === 0 ? <Empty title="Onay bekleyen cevap yok">Asistan emin olamadığı bir cevabı hazırlayıp burada bekletir.</Empty> : drafts.map((e) => (
        <div className="card" key={e.id}>
          <div><strong>{e.to}</strong> — {e.subject}</div>
          <div className="hint">{e.reasons.length ? `Neden size bıraktı: ${e.reasons.join("; ")}` : "Onay bekliyor"}</div>
          {detail(e)}
          <div className="actions">
            <button className="primary" disabled={busy === e.id} onClick={() => act(e.id, "approve")}>Onayla ve gönder</button>
            <button className="danger" disabled={busy === e.id} onClick={() => confirm("Bu cevap silinsin mi? Müşteriye gönderilmez.") && act(e.id, "discard")}>Sil</button>
          </div>
        </div>
      ))}

      <h2>Gitmeyi bekleyen otomatik cevaplar</h2>
      <p className="help" style={{ marginTop: -4 }}>Asistan bunları emin olduğu için hazırladı ve belirtilen saatte kendiliğinden gönderecek. Göndermesini istemiyorsanız iptal edin.</p>
      {scheduled.length === 0 ? <Empty title="Bekleyen otomatik cevap yok" /> : (
        <Table>
          <thead><tr><th>Kime</th><th>Konu ve içerik</th><th>Ne zaman gidecek</th><th></th></tr></thead>
          <tbody>{scheduled.map((e) => (
            <tr key={e.id}><td>{e.to}</td><td>{e.subject}{detail(e)}</td><td>{new Date(e.send_at * 1000).toLocaleString("tr-TR")}</td>
              <td className="num"><button className="small" disabled={busy === e.id} onClick={() => act(e.id, "cancel")}>Göndermeyi iptal et</button></td></tr>
          ))}</tbody>
        </Table>
      )}

      <h2>Gönderilemeyenler</h2>
      {state.failed.length === 0 ? <Empty title="Gönderilemeyen cevap yok" /> : (
        <Table>
          <thead><tr><th>Kime</th><th>Konu ve içerik</th><th className="num">Deneme</th><th>Neden</th></tr></thead>
          <tbody>{state.failed.map((e) => <tr key={e.id}><td>{e.to}</td><td>{e.subject}{detail(e)}</td><td className="num">{e.attempts}</td><td>{e.last_error}</td></tr>)}</tbody>
        </Table>
      )}
    </>
  );
}
