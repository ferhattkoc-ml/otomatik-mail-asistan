"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { api, RequestRow, send, STATUS_LABEL, STATUS_ORDER, Unauthorized } from "@/lib/api";

function Detail() {
  const key = useSearchParams().get("key") ?? "";
  const [req, setReq] = useState<RequestRow | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!key) return;
    api<RequestRow>(`/api/requests/${encodeURIComponent(key)}`)
      .then(setReq)
      .catch((e) => {
        if (e instanceof Unauthorized) window.location.href = "/login";
        else setError("Talep bulunamadı.");
      });
  }, [key]);

  async function setStatus(status: string) {
    setBusy(true);
    setError("");
    try {
      setReq(await send<RequestRow>("PUT", `/api/requests/${encodeURIComponent(key)}/status`, { status }));
    } catch {
      setError("Durum değiştirilemedi.");
    }
    setBusy(false);
  }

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

      {req.catalog_stale && <p className="warn">Katalog güncel değildi: fiyat ve stok müşteriye yazılmadı.</p>}
      {req.notes.map((n) => <p key={n} className="warn">{n}</p>)}

      <h2>Durum</h2>
      <div className="tabs" role="group" aria-label="Talep durumu">
        {STATUS_ORDER.map((s) => (
          <button key={s} disabled={busy} className={req.status === s ? "tab on" : "tab"}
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
