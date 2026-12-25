"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, RequestRow, STATUS_LABEL, STATUS_ORDER, Unauthorized } from "@/lib/api";

export default function RequestsPage() {
  const [rows, setRows] = useState<RequestRow[] | null>(null);
  const [filter, setFilter] = useState<string>("hepsi");
  const [error, setError] = useState("");

  useEffect(() => {
    api<RequestRow[]>("/api/requests")
      .then(setRows)
      .catch((e) => {
        if (e instanceof Unauthorized) window.location.href = "/login";
        else setError("Talepler alınamadı.");
      });
  }, []);

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!rows) return <p>Yükleniyor…</p>;

  const shown = filter === "hepsi" ? rows : rows.filter((r) => r.status === filter);
  const count = (s: string) => (s === "hepsi" ? rows.length : rows.filter((r) => r.status === s).length);

  return (
    <>
      <h1>Talepler</h1>
      <div className="tabs" role="tablist" aria-label="Duruma göre süz">
        {["hepsi", ...STATUS_ORDER].map((s) => (
          <button key={s} role="tab" aria-selected={filter === s} className={filter === s ? "tab on" : "tab"}
                  onClick={() => setFilter(s)}>
            {s === "hepsi" ? "Hepsi" : STATUS_LABEL[s]} <span className="badge">{count(s)}</span>
          </button>
        ))}
      </div>
      {shown.length === 0 ? (
        <p className="empty">Bu durumda talep yok.</p>
      ) : (
        <table>
          <thead>
            <tr><th>Müşteri</th><th>Kalem</th><th>Toplam</th><th>Durum</th><th>Sorumlu</th><th>Tarih</th></tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.key}>
                <td>
                  <Link href={`/talepler/ayrinti?key=${encodeURIComponent(r.key)}`}>
                    {r.contact.name || r.contact.email}
                  </Link>
                </td>
                <td>{r.lines.length}{r.notes.length > 0 && <span className="badge"> inceleme</span>}</td>
                <td>{r.grand_total ?? r.lines[0]?.total ?? "-"}</td>
                <td><span className="badge">{STATUS_LABEL[r.status] ?? r.status}</span>{r.owner && r.owner !== "asistan" && <span className="badge"> ekipte</span>}</td>
                <td>{r.assignee || "-"}</td>
                <td>{r.created}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
