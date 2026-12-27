"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, SidePanel, Table } from "@/components/ui";
import { api, INTENT_LABEL, STATUS_LABEL, Unauthorized } from "@/lib/api";

type Row = { address: string; last_at: number; mails: number; requests: number };
type Detail = {
  address: string; first_at: number; last_at: number; mails: number; topics: Record<string, number>;
  products: { code: string; count: number }[]; requests: { key: string; status: string; created_at: number; exists: boolean }[];
};
const when = (t: number) => (t ? new Date(t * 1000).toLocaleDateString("tr-TR") : "-");

function Customers() {
  const first = useSearchParams().get("adres") ?? "";
  const [rows, setRows] = useState<Row[] | null>(null);
  const [days, setDays] = useState(0);
  const [q, setQ] = useState("");
  const [error, setError] = useState("");
  const [open, setOpen] = useState(first);
  const [detail, setDetail] = useState<Detail | null | "yok">(null);

  useEffect(() => {
    api<{ memory_days: number; items: Row[] }>(`/api/customers?q=${encodeURIComponent(q)}`)
      .then((r) => { setRows(r.items); setDays(r.memory_days); })
      .catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Müşteri listesi alınamadı."); });
  }, [q]);

  useEffect(() => {
    if (!open) { setDetail(null); return; }
    setDetail(null);
    api<Detail>(`/api/customers/detail?address=${encodeURIComponent(open)}`).then(setDetail).catch(() => setDetail("yok"));
  }, [open]);
  const close = useCallback(() => setOpen(""), []);

  if (error) return <Notice kind="error">{error}</Notice>;
  return (
    <>
      <PageHead title="Müşteriler" lead={`Size yazan kişilerin kısa özeti: kaç kez yazdığı, hangi ürünleri sorduğu, önceki talepleri. Mail metni burada tutulmaz; kayıtlar ${days || "belirli"} gün sonra silinir (Gizlilik sayfasından değişir).`} />
      <div className="field" style={{ maxWidth: 360 }}>
        <label htmlFor="ara">Adresle ara</label>
        <input id="ara" value={q} onChange={(e) => setQ(e.target.value)} placeholder="ali@firma.com" />
      </div>
      {!rows ? <Loading /> : rows.length === 0 ? <Empty title={q ? "Eşleşen müşteri yok" : "Henüz kayıt yok"}>{q ? "Başka bir adres deneyin." : "Müşteriler mail yazdıkça burada listelenir."}</Empty> : (
        <Table>
          <thead><tr><th>Adres</th><th className="num">Mail</th><th className="num">Talep</th><th>Son yazış</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.address}>
              <td><button className="rowlink" onClick={() => setOpen(r.address)}>{r.address}</button></td>
              <td className="num">{r.mails}</td><td className="num">{r.requests || "-"}</td><td>{when(r.last_at)}</td>
            </tr>
          ))}</tbody>
        </Table>
      )}
      {open && (
        <SidePanel title={open} subtitle="Müşteri özeti" onClose={close}>
          {detail === null ? <Loading /> : detail === "yok" ? <Notice kind="warn">Bu adres için kayıt yok (saklama süresi dolmuş ya da silinmiş olabilir).</Notice> : (
            <>
              <section className="cards">
                <div className="card"><div className="label">Yazdığı mail</div><div className="value" style={{ fontSize: 22 }}>{detail.mails}</div></div>
                <div className="card"><div className="label">İlk yazış</div><div>{when(detail.first_at)}</div></div>
                <div className="card"><div className="label">Son yazış</div><div>{when(detail.last_at)}</div></div>
              </section>
              <h3>İlgilendiği ürünler</h3>
              {detail.products.length === 0 ? <p className="hint">Henüz ürün sormamış.</p> : (
                <Table><thead><tr><th>Ürün kodu</th><th className="num">Kaç kez sordu</th></tr></thead>
                  <tbody>{detail.products.map((p) => <tr key={p.code}><td>{p.code}</td><td className="num">{p.count}</td></tr>)}</tbody></Table>
              )}
              <h3>Konular</h3>
              {Object.keys(detail.topics).length === 0 ? <p className="hint">Kayıt yok.</p> : <p>{Object.entries(detail.topics).map(([k, n]) => `${INTENT_LABEL[k] ?? k} (${n})`).join(", ")}</p>}
              <h3>Önceki talepler</h3>
              {detail.requests.length === 0 ? <p className="hint">Talep yok.</p> : (
                <Table><thead><tr><th>Tarih</th><th>Durum</th></tr></thead>
                  <tbody>{detail.requests.map((r) => <tr key={r.key}><td>{when(r.created_at)}</td><td>{r.exists ? (STATUS_LABEL[r.status] ?? r.status) : "kayıt silinmiş"}</td></tr>)}</tbody></Table>
              )}
            </>
          )}
        </SidePanel>
      )}
    </>
  );
}

export default function CustomersPage() {
  return <Suspense fallback={<Loading />}><Customers /></Suspense>;
}
