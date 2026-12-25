"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { api, Claim, LockedByOther, RequestRow, send, STATUS_LABEL, STATUS_ORDER, Unauthorized } from "@/lib/api";

function Detail() {
  const key = useSearchParams().get("key") ?? "";
  const [req, setReq] = useState<RequestRow | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [claim, setClaim] = useState<Claim | null>(null);
  const [lockedBy, setLockedBy] = useState("");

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

  if (error && !req) return <p className="error" role="alert">{error}</p>;
  if (!req) return <p>Yükleniyor…</p>;

  return (
    <>
      <p><Link href="/talepler">← Talepler</Link></p>
      <h1>{req.contact.name || req.contact.email}</h1>

      <section className="cards" aria-label="İletişim">
        <div className="card"><div className="label">E-posta</div><div>{req.contact.email || "-"}</div></div>
        <div className="card"><div className="label">Telefon</div><div>{req.contact.phone || "-"}</div></div>
        <div className="card"><div className="label">Genel toplam</div><div className="value" style={{ fontSize: 20 }}>{req.grand_total ?? "-"}</div></div>
      </section>

      {lockedBy && (
        <p className="warn" role="status">
          Bu kaydı şu an <strong>{lockedBy}</strong> düzenliyor; yalnız görüntüleyebilirsiniz. Kilit en geç 2 dakikada kendiliğinden düşer.
        </p>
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

      {req.catalog_stale && <p className="warn">Katalog güncel değildi: fiyat ve stok müşteriye yazılmadı.</p>}
      {req.notes.map((n) => <p key={n} className="warn">{n}</p>)}

      <h2>Durum</h2>
      <div className="tabs" role="group" aria-label="Talep durumu">
        {STATUS_ORDER.map((s) => (
          <button key={s} disabled={readOnly} className={req.status === s ? "tab on" : "tab"}
                  aria-pressed={req.status === s} onClick={() => setStatus(s)}>
            {STATUS_LABEL[s]}
          </button>
        ))}
      </div>
      {error && <p className="error" role="alert">{error}</p>}

      <h2>Kalemler</h2>
      <table>
        <thead>
          <tr><th>Kalem</th><th>Kod</th><th>Adet</th><th>Stok</th><th>Birim fiyat</th><th>Toplam</th></tr>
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
      </table>
    </>
  );
}

export default function RequestDetailPage() {
  return (
    <Suspense fallback={<p>Yükleniyor…</p>}>
      <Detail />
    </Suspense>
  );
}
