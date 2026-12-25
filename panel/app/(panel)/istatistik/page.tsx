"use client";

import { useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, Stat, Table } from "@/components/ui";
import { api, INTENT_LABEL, RESULT_LABEL, Stats, Unauthorized } from "@/lib/api";

// Teknik neden kodlarını sade Türkçeye çevirir; bilinmeyeni olduğu gibi bırakır.
const SKIP: Record<string, string> = {
  auto_reply: "Otomatik gönderilmiş mail (cevaplanmaz)", out_of_office: "Tatil / ofis dışı otomatik cevabı", bounce: "Geri dönen mail",
  newsletter: "Bülten / toplu mail", no_reply_address: "Cevaplanamayan (no-reply) adres", no_sender: "Gönderen adresi yok", self: "Kendi gönderdiğimiz mail",
};
function reason(r: string): string {
  const m = r.match(/^ön eleme: (\w*)$/);
  if (m) return `Ön elemede atlandı: ${SKIP[m[1]] ?? m[1]}`;
  return r.charAt(0).toUpperCase() + r.slice(1);
}
const pct = (n: number, total: number) => (total ? `%${Math.round((n / total) * 100)}` : "-");

export default function StatsPage() {
  const [days, setDays] = useState(30);
  const [s, setS] = useState<Stats | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    setS(null);
    api<Stats>(`/api/stats?days=${days}`).then(setS).catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("İstatistikler alınamadı."); });
  }, [days]);
  if (error) return <Notice kind="error">{error}</Notice>;
  return (
    <>
      <PageHead title="İstatistik" lead="Asistanın ne kadar mail işlediği ve ne kadarını kendi başına cevapladığı." />
      <div className="tabs" role="group" aria-label="Dönem">
        {[7, 30, 90].map((d) => <button key={d} className={days === d ? "tab on" : "tab"} aria-pressed={days === d} onClick={() => setDays(d)}>Son {d} gün</button>)}
      </div>
      {!s ? <Loading /> : s.total === 0 ? <Empty title="Bu dönemde işlenen mail yok">Asistan mail işlemeye başlayınca burada özet görünür.</Empty> : <Body s={s} />}
    </>
  );
}

function Body({ s }: { s: Stats }) {
  const auto = s.by_result.auto ?? 0;
  const days = Object.entries(s.daily);
  const max = Math.max(...days.map(([, n]) => n), 1);
  return (
    <>
      <section className="cards" aria-label="Özet">
        <Stat label="İşlenen mail" value={s.total} />
        <Stat label="Asistanın kendi cevapladığı" value={pct(auto, s.total)} hint={`${auto} mail`} />
        <Stat label="Size bıraktığı" value={pct(s.handoff, s.total)} hint={`${s.handoff} mail`} />
        <Stat label="Üslubu düzeltilen cevap" value={pct(s.polished, s.total)} hint={`${s.polished} mail`} />
      </section>

      <h2>Günlük mail sayısı</h2>
      {days.length < 2 && <p className="help" style={{ marginTop: -4 }}>Yalnız {days.length} günlük veri var; zamanla grafik dolacak.</p>}
      <div className="bars" role="img" aria-label="Günlük işlenen mail sayısı">
        {days.map(([day, n]) => (
          <div key={day} className="bar" title={`${day}: ${n} mail`}>
            <strong style={{ color: "var(--text)" }}>{n}</strong>
            <div className="fill" style={{ height: `${Math.max(4, (n / max) * 100)}%` }} />
            <span>{day.slice(5).replace("-", ".")}</span>
          </div>
        ))}
      </div>

      <div className="two">
        <div><h2>Mailler nasıl sonuçlandı?</h2><Rows rows={Object.entries(s.by_result).map(([k, n]) => [RESULT_LABEL[k] ?? k, n])} total={s.total} /></div>
        <div><h2>Müşteriler ne istedi?</h2><Rows rows={Object.entries(s.by_intent).map(([k, n]) => [INTENT_LABEL[k] ?? k, n])} total={s.total} /></div>
      </div>

      <h2>Asistan neden size bıraktı?</h2>
      {s.top_reasons.length === 0 ? <Empty title="Kayıt yok" /> : (
        <Table><thead><tr><th>Neden</th><th className="num">Adet</th></tr></thead>
          <tbody>{s.top_reasons.map((r) => <tr key={r.reason}><td>{reason(r.reason)}</td><td className="num">{r.count}</td></tr>)}</tbody></Table>
      )}
    </>
  );
}

function Rows({ rows, total }: { rows: [string, number][]; total: number }) {
  return (
    <Table><thead><tr><th></th><th className="num">Adet</th><th>Oran</th></tr></thead>
      <tbody>{rows.map(([k, n]) => (
        <tr key={k}><td>{k}</td><td className="num">{n}</td>
          <td style={{ minWidth: 120 }}><div className="meter" aria-label={pct(n, total)}><span style={{ width: `${Math.round((n / total) * 100)}%` }} /></div></td></tr>
      ))}</tbody></Table>
  );
}
