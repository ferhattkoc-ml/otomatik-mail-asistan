"use client";

import { useCallback, useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, SidePanel, Stat, Table } from "@/components/ui";
import { api, Counts, OutboxRow, send, Unauthorized } from "@/lib/api";

type State = { counts: Counts; pending: OutboxRow[]; failed: OutboxRow[] };

export default function OutboxPage() {
  const [state, setState] = useState<State | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<number | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [text, setText] = useState("");
  const [shown, setShown] = useState<OutboxRow | null>(null);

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

  async function saveEdit(id: number) {
    setBusy(id); setError("");
    try { await send("PUT", `/api/outbox/${id}/body`, { body: text }); setEditing(null); }
    catch { setError("Metin kaydedilemedi: boş olamaz ve taslak bu sırada gönderilmiş ya da silinmiş olabilir."); }
    await load(); setBusy(null);
  }

  if (!state) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const detail = (e: OutboxRow) => <button className="rowlink" style={{ fontWeight: 500 }} onClick={() => setShown(e)}>Gelen maili ve cevabı göster</button>;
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
          {editing === e.id ? (
            <div>
              <label htmlFor={`metin-${e.id}`}>Müşteriye gidecek metin</label>
              <textarea id={`metin-${e.id}`} rows={14} value={text} onChange={(ev) => setText(ev.target.value)} style={{ width: "100%" }} />
              <div className="hint">Tutarları ve ürün kodlarını kendiniz kontrol edin; değiştirdiğiniz metin olduğu gibi gider.</div>
              <div className="actions">
                <button className="primary" disabled={busy === e.id || !text.trim()} onClick={() => saveEdit(e.id)}>Metni kaydet</button>
                <button disabled={busy === e.id} onClick={() => setEditing(null)}>Vazgeç</button>
              </div>
            </div>
          ) : detail(e)}
          <div className="actions">
            <button disabled={busy === e.id || editing === e.id} onClick={() => { setEditing(e.id); setText(e.body); }}>Metni düzenle</button>
            <button className="primary" disabled={busy === e.id || editing === e.id} onClick={() => act(e.id, "approve")}>Onayla ve gönder</button>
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
      {shown && (
        <SidePanel title={shown.to} subtitle={shown.subject} onClose={() => setShown(null)}>
          {shown.reasons.length > 0 && <Notice kind="info" title="Neden size bıraktı?">{shown.reasons.join("; ")}</Notice>}
          <h3>Müşterinin yazdığı</h3>
          {shown.incoming ? (
            <>
              <div className="hint">{shown.incoming.name ? `${shown.incoming.name} <${shown.incoming.sender}>` : shown.incoming.sender}: {shown.incoming.subject}</div>
              <pre className="mailbody">{shown.incoming.text}</pre>
              {shown.incoming.attachments.length > 0 && <div className="hint">Ekler: {shown.incoming.attachments.join(", ")}</div>}
            </>
          ) : <div className="hint">Gelen mailin metni bulunamadı (saklama süresi dolmuş olabilir).</div>}
          <h3>Asistanın cevabı</h3>
          <pre className="mailbody">{shown.body}</pre>
        </SidePanel>
      )}
    </>
  );
}
