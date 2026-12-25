"use client";

import { useEffect, useState } from "react";
import { api, INTENT_LABEL, RESULT_LABEL, Stats, Unauthorized } from "@/lib/api";

export default function StatsPage() {
  const [days, setDays] = useState(30);
  const [s, setS] = useState<Stats | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setS(null);
    api<Stats>(`/api/stats?days=${days}`).then(setS).catch((e) => {
      if (e instanceof Unauthorized) window.location.href = "/login";
      else setError("İstatistikler alınamadı.");
    });
  }, [days]);

  if (error) return <p className="error" role="alert">{error}</p>;
  return (
    <>
      <h1>İstatistik</h1>
      <div className="tabs" role="group" aria-label="Dönem">
        {[7, 30, 90].map((d) => (
          <button key={d} className={days === d ? "tab on" : "tab"} aria-pressed={days === d} onClick={() => setDays(d)}>Son {d} gün</button>
        ))}
      </div>
      {!s ? <p>Yükleniyor…</p> : s.total === 0 ? <p className="empty">Bu dönemde işlenen mail yok.</p> : <Body s={s} />}
    </>
  );
}

const pct = (n: number, total: number) => (total ? `%${Math.round((n / total) * 100)}` : "-");

function Body({ s }: { s: Stats }) {
  const auto = s.by_result.auto ?? 0;
  const days = Object.entries(s.daily);
  const max = Math.max(...days.map(([, n]) => n), 1);
  return (
    <>
      <section className="cards" aria-label="Özet">
        <div className="card"><div className="label">İşlenen mail</div><div className="value">{s.total}</div></div>
        <div className="card"><div className="label">Otomatik cevap</div><div className="value">{pct(auto, s.total)}</div><div className="hint">{auto} mail</div></div>
        <div className="card"><div className="label">İnsana düşen</div><div className="value">{pct(s.handoff, s.total)}</div><div className="hint">{s.handoff} mail</div></div>
        <div className="card"><div className="label">Cilalanan cevap</div><div className="value">{pct(s.polished, s.total)}</div><div className="hint">{s.polished} mail</div></div>
      </section>

      <h2>Günlük mail</h2>
      <div className="bars" role="img" aria-label="Günlük işlenen mail sayısı">
        {days.map(([day, n]) => (
          <div key={day} className="bar" title={`${day}: ${n}`}>
            <div className="fill" style={{ height: `${Math.max(4, (n / max) * 100)}%` }} />
            <span>{day.slice(5)}</span>
          </div>
        ))}
      </div>

      <div className="two">
        <div>
          <h2>Sonuç</h2>
          <Table rows={Object.entries(s.by_result).map(([k, n]) => [RESULT_LABEL[k] ?? k, n])} total={s.total} />
        </div>
        <div>
          <h2>Niyet</h2>
          <Table rows={Object.entries(s.by_intent).map(([k, n]) => [INTENT_LABEL[k] ?? k, n])} total={s.total} />
        </div>
      </div>

      <h2>Insana düşme nedenleri</h2>
      {s.top_reasons.length === 0 ? <p className="empty">Neden kaydı yok.</p> : (
        <table><thead><tr><th>Neden</th><th>Adet</th></tr></thead>
          <tbody>{s.top_reasons.map((r) => <tr key={r.reason}><td>{r.reason}</td><td>{r.count}</td></tr>)}</tbody></table>
      )}
    </>
  );
}

function Table({ rows, total }: { rows: [string, number][]; total: number }) {
  return (
    <table><thead><tr><th>Ad</th><th>Adet</th><th>Oran</th></tr></thead>
      <tbody>{rows.map(([k, n]) => <tr key={k}><td>{k}</td><td>{n}</td><td>{pct(n, total)}</td></tr>)}</tbody></table>
  );
}
