"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Loading, Notice, PageHead, Table } from "@/components/ui";
import { api, ApiError, Claim, LockedByOther, QuotePreview, RequestRow, send, STATUS_LABEL, STATUS_ORDER, Unauthorized } from "@/lib/api";

/** Talep ayrıntısı: sayfada ya da sağdan açılan panelde (`embedded`) aynı bileşen kullanılır. */
export function RequestDetail({ reqKey: key, embedded = false }: { reqKey: string; embedded?: boolean }) {
  const [req, setReq] = useState<RequestRow | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [claim, setClaim] = useState<Claim | null>(null);
  const [lockedBy, setLockedBy] = useState("");
  const [quote, setQuote] = useState<QuotePreview | null>(null);
  const [quoteMsg, setQuoteMsg] = useState("");
  const [drafted, setDrafted] = useState(false);

  // Kilit: sayfa açıkken alınır ve 30 sn'de bir yenilenir; ayrılırken bırakılır.
  useEffect(() => {
    if (!key) return;
    let stopped = false;
    const url = `/api/lock/${encodeURIComponent(key)}`;
    const beat = async () => {
      try { const c = await send<Claim>("POST", url, {}); if (!stopped) { setClaim(c); setLockedBy(""); } }
      catch (e) {
        if (e instanceof LockedByOther && !stopped) setLockedBy(e.holder);
        if (e instanceof Unauthorized) window.location.href = "/login";
      }
    };
    void beat();
    const timer = setInterval(beat, 30000);
    return () => { stopped = true; clearInterval(timer); void send("DELETE", url, {}).catch(() => {}); };
  }, [key]);

  async function act<T>(fn: () => Promise<T>, after?: (r: T) => void) {
    setBusy(true); setError("");
    try { const r = await fn(); after?.(r); }
    catch (e) {
      if (e instanceof LockedByOther) { setLockedBy(e.holder); setError(`Bu kaydı şu an ${e.holder} düzenliyor.`); }
      else setError("İşlem yapılamadı.");
    }
    setBusy(false);
  }

  useEffect(() => {
    if (!key) return;
    api<RequestRow>(`/api/requests/${encodeURIComponent(key)}`)
      .then(setReq)
      .catch((e) => {
        if (e instanceof Unauthorized) window.location.href = "/login";
        else setError("Talep bulunamadı.");
      });
  }, [key]);

  const setStatus = (status: string) =>
    act(() => send<RequestRow>("PUT", `/api/requests/${encodeURIComponent(key)}/status`, { status }), setReq);
  const post = (path: string, body: unknown = {}) =>
    act(() => send<Claim>("POST", `/api/${path}/${encodeURIComponent(key)}`, body), setClaim);
  const assign = (assignee: string) =>
    act(() => send<Claim>("PUT", `/api/assignee/${encodeURIComponent(key)}`, { assignee }), setClaim);
  const readOnly = busy || lockedBy !== "";
  const base = `/api/requests/${encodeURIComponent(key)}/quote`;
  const prepareQuote = () => {
    setQuoteMsg(""); setDrafted(false);
    return act(() => api<QuotePreview>(base), setQuote).then(() => undefined);
  };
  const sendQuote = async () => {
    setBusy(true); setQuoteMsg("");
    try { setQuote(await send<QuotePreview>("POST", base, {})); setDrafted(true); }
    catch (e) {
      if (e instanceof LockedByOther) setQuoteMsg(`Bu kaydı şu an ${e.holder} düzenliyor.`);
      else if (e instanceof ApiError && e.detail) setQuoteMsg(e.detail);
      else setQuoteMsg("Teklif taslağı oluşturulamadı.");
    }
    setBusy(false);
  };

  if (error && !req) return <Notice kind="error">{error}</Notice>;
  if (!req) return <Loading />;

  return (
    <>
      {!embedded && <PageHead back={{ href: "/talepler", label: "Müşteri talepleri" }} title={req.contact.name || req.contact.email || "Adsız müşteri"} lead="Müşterinin istediği ürünler ve asistanın hazırladığı fiyatlar." />}
      {req.contact.email && <p className="hint" style={{ marginTop: 0 }}><Link href={`/musteriler?adres=${encodeURIComponent(req.contact.email)}`}>Bu müşterinin önceki yazışmalarına bak</Link></p>}

      <section className="cards" aria-label="İletişim">
        <div className="card"><div className="label">E-posta</div><div>{req.contact.email || "-"}</div></div>
        <div className="card"><div className="label">Telefon</div><div>{req.contact.phone || "-"}</div></div>
        <div className="card"><div className="label">Genel toplam</div><div className="value" style={{ fontSize: 22 }}>{req.grand_total ?? "-"}</div></div>
      </section>

      {lockedBy && (
        <Notice kind="warn" title={`${lockedBy} bu kaydı düzenliyor`}>Siz yalnız görüntüleyebilirsiniz. Kilit en geç 2 dakikada kendiliğinden düşer.</Notice>
      )}
      {claim && (
        <section className="card" aria-label="Görüşme sahipliği" style={{ marginBottom: "var(--space-4)" }}>
          <div>
            Görüşme: <strong>{claim.owner === "insan" ? "Ekipte (asistan susuyor)" : claim.owner === "devirde" ? "Devirde (asistan susuyor)" : "Asistanda"}</strong>
            {claim.owner_reason && <span className="hint"> — {claim.owner_reason}</span>}
          </div>
          <div className="actions">
            {claim.owner === "asistan"
              ? <button disabled={readOnly} onClick={() => post("takeover", { reason: "ekip devraldı" })}>Devral</button>
              : <button disabled={readOnly} onClick={() => post("giveback")}>Asistana geri ver</button>}
            <label htmlFor="assignee" style={{ margin: 0, alignSelf: "center" }}>Sorumlu</label>
            <select id="assignee" style={{ maxWidth: 220 }} value={claim.assignee} disabled={readOnly} onChange={(e) => assign(e.target.value)}>
              <option value="">Atanmamış</option>
              {claim.users.map((u) => <option key={u} value={u}>{u}</option>)}
            </select>
          </div>
        </section>
      )}

      {req.catalog_stale && <Notice kind="warn">Katalog güncel değildi: fiyat ve stok müşteriye yazılmadı.</Notice>}
      {req.notes.map((n) => <Notice key={n} kind="warn">{n}</Notice>)}

      <h2>Bu talep ne durumda?</h2>
      <div className="tabs" role="group" aria-label="Talep durumu">
        {STATUS_ORDER.map((s) => (
          <button key={s} disabled={readOnly} className={req.status === s ? "tab on" : "tab"}
                  aria-pressed={req.status === s} onClick={() => setStatus(s)}>
            {STATUS_LABEL[s]}
          </button>
        ))}
      </div>
      {error && <Notice kind="error">{error}</Notice>}

      <h2>Teklif</h2>
      <section className="card" aria-label="Teklif hazırlama" style={{ marginBottom: "var(--space-4)" }}>
        <p className="hint" style={{ marginTop: 0 }}>Fiyat ve toplamlar kataloğun o anki durumundan hesaplanır. Teklif önce size gelir; siz onaylamadan müşteriye gitmez.</p>
        <div className="actions">
          <button disabled={readOnly || req.status === "kapandi"} onClick={prepareQuote}>{quote ? "Teklifi yeniden hesapla" : "Teklifi hazırla"}</button>
          {quote?.ok && !drafted && <button className="primary" disabled={readOnly || req.status === "kapandi"} onClick={sendQuote}>Onaya gönder</button>}
        </div>
        {quoteMsg && <Notice kind="error">{quoteMsg}</Notice>}
        {quote && !quote.ok && (
          <Notice kind="error" title="Teklif hazırlanamadı">
            <ul>{quote.problems.map((p) => <li key={p}>{p}</li>)}</ul>
          </Notice>
        )}
        {quote?.ok && (
          <>
            {quote.warnings.map((w) => <Notice key={w} kind="warn">{w}</Notice>)}
            {drafted
              ? <Notice kind="ok" title="Teklif taslağı hazır">Onay bekleyen cevaplarda: <Link href="/kuyruk">Giden mailler</Link>. Onaylayınca müşteriye gider ve bu talep "Teklif verildi" olur.</Notice>
              : <div className="hint">Alıcı: {quote.to || "-"}</div>}
            <pre className="mailbody">{quote.text}</pre>
          </>
        )}
      </section>

      <h2>İstenen ürünler</h2>
      <Table>
        <thead>
          <tr><th>Ürün</th><th>Kod</th><th className="num">Adet</th><th>Stok</th><th className="num">Birim fiyat</th><th className="num">Toplam</th></tr>
        </thead>
        <tbody>
          {req.lines.map((l, i) => (
            <tr key={i}>
              <td>{l.description}{!l.resolved && <span className="badge"> çözülmedi{l.note ? `: ${l.note}` : ""}</span>}</td>
              <td>{l.code ?? "-"}</td>
              <td>{l.quantity ?? "-"}</td>
              <td>{l.in_stock === null ? "-" : l.in_stock ? "yeterli" : "yetersiz"}</td>
              <td>{l.unit_price ?? "-"}</td>
              <td>{l.total ?? "-"}</td>
            </tr>
          ))}
        </tbody>
      </Table>
    </>
  );
}
