"use client";

import { useCallback, useEffect, useState } from "react";
import { RequestDetail } from "@/components/RequestDetail";
import { Empty, Loading, Notice, PageHead, SidePanel, Table } from "@/components/ui";
import { api, RequestRow, STATUS_LABEL, STATUS_ORDER, Unauthorized } from "@/lib/api";

const TONE: Record<string, string> = { yeni: "warn", arandi: "accent", teklif_verildi: "accent", siparis_onaylandi: "ok", kapandi: "ok" };

export default function RequestsPage() {
  const [rows, setRows] = useState<RequestRow[] | null>(null);
  const [filter, setFilter] = useState<string>("hepsi");
  const [error, setError] = useState("");

  const [open, setOpen] = useState<RequestRow | null>(null);
  const load = useCallback(() => {
    api<RequestRow[]>("/api/requests").then(setRows).catch((e) => {
      if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Talepler alınamadı.");
    });
  }, []);
  useEffect(() => { load(); }, [load]);
  const close = useCallback(() => { setOpen(null); load(); }, [load]);

  if (error) return <Notice kind="error">{error}</Notice>;
  if (!rows) return <Loading />;
  const shown = filter === "hepsi" ? rows : rows.filter((r) => r.status === filter);
  const count = (s: string) => (s === "hepsi" ? rows.length : rows.filter((r) => r.status === s).length);
  return (
    <>
      <PageHead title="Müşteri talepleri" lead="Müşterilerin sorduğu ürünler ve asistanın hazırladığı fiyat teklifleri. Bir müşteriye tıklayınca ayrıntı sağdan açılır; aradığınızı veya teklif verdiğinizi oradan işaretlersiniz." />
      <div className="tabs" role="tablist" aria-label="Duruma göre süz">
        {["hepsi", ...STATUS_ORDER].map((s) => (
          <button key={s} role="tab" aria-selected={filter === s} className={filter === s ? "tab on" : "tab"} onClick={() => setFilter(s)}>
            {s === "hepsi" ? "Hepsi" : STATUS_LABEL[s]} <span className="badge">{count(s)}</span>
          </button>
        ))}
      </div>
      {shown.length === 0 ? <Empty title="Bu durumda talep yok">{rows.length === 0 ? "Müşteri fiyat veya stok sorduğunda talepler burada listelenir." : "Başka bir sekmeye bakın."}</Empty> : (
        <Table>
          <thead><tr><th>Müşteri</th><th className="num">Ürün</th><th className="num">Tutar</th><th>Durum</th><th>İlgilenen</th><th>Tarih</th></tr></thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.key}>
                <td><button className="rowlink" onClick={() => setOpen(r)}>{r.contact.name || r.contact.email || "Adsız müşteri"}</button>
                  {r.contact.name && <div className="hint">{r.contact.email}</div>}</td>
                <td className="num">{r.lines.length}{r.notes.length > 0 && <> <span className="badge warn">inceleme</span></>}</td>
                <td className="num">{r.grand_total ?? r.lines[0]?.total ?? <span className="hint">—</span>}</td>
                <td><span className={`badge ${TONE[r.status] ?? ""}`}>{STATUS_LABEL[r.status] ?? r.status}</span>{r.owner && r.owner !== "asistan" && <> <span className="badge">ekipte</span></>}</td>
                <td>{r.assignee || <span className="hint">—</span>}</td>
                <td>{r.created}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {open && (
        <SidePanel title={open.contact.name || open.contact.email || "Adsız müşteri"} subtitle="Müşterinin istediği ürünler ve asistanın hazırladığı fiyatlar" onClose={close}>
          <RequestDetail reqKey={open.key} embedded />
        </SidePanel>
      )}
    </>
  );
}
