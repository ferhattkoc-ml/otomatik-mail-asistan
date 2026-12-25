"use client";

import { useEffect, useState } from "react";
import { api, Counts, OutboxRow, RequestRow, Unauthorized } from "@/lib/api";

type Today = { counts: Counts; requests: RequestRow[]; drafts: OutboxRow[] };

export default function TodayPage() {
  const [data, setData] = useState<Today | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([
      api<Counts>("/api/queue"),
      api<RequestRow[]>("/api/requests?status=yeni"),
      api<OutboxRow[]>("/api/outbox?kind=draft&status=pending"),
    ])
      .then(([counts, requests, drafts]) => setData({ counts, requests, drafts }))
      .catch((e) => {
        if (e instanceof Unauthorized) window.location.href = "/login";
        else setError("Veriler alınamadı. API çalışıyor mu?");
      });
  }, []);

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!data) return <p>Yükleniyor…</p>;

  const { counts, requests, drafts } = data;
  return (
    <>
      <h1>Bugün</h1>
      <section className="cards" aria-label="Özet">
        <Card label="Yeni talep" value={requests.length} hint="henüz ele alınmadı" />
        <Card label="Bekleyen taslak" value={drafts.length} hint="insan onayı bekliyor" alert={drafts.length > 0} />
        <Card label="İşlenen mail" value={counts.done} hint={`${counts.queued} sırada`} />
        <Card label="Başarısız" value={counts.failed} hint="yeniden denenmedi" alert={counts.failed > 0} />
      </section>

      <h2>Yeni talepler</h2>
      {requests.length === 0 ? (
        <p className="empty">Yeni talep yok.</p>
      ) : (
        <table>
          <thead>
            <tr><th>Müşteri</th><th>Kalem</th><th>Toplam</th><th>Tarih</th></tr>
          </thead>
          <tbody>
            {requests.map((r) => (
              <tr key={r.key}>
                <td>{r.contact.name || r.contact.email}</td>
                <td>{r.lines.length} kalem{r.notes.length > 0 && <span className="badge"> inceleme gerekli</span>}</td>
                <td>{r.grand_total ?? r.lines[0]?.total ?? "-"}</td>
                <td>{r.created}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function Card({ label, value, hint, alert }: { label: string; value: number; hint: string; alert?: boolean }) {
  return (
    <div className={`card${alert ? " alert" : ""}`}>
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      <div className="hint">{hint}</div>
    </div>
  );
}
