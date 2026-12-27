"use client";

import { Empty, Loading, Notice, PageHead, Stat, Table } from "@/components/ui";
import { INTENT_LABEL, Measure, RESULT_LABEL, Stats } from "@/lib/api";
import { PeriodTabs, pct, useStats } from "@/lib/useStats";

export default function StatsSummary() {
  const { days, setDays, s, m, error } = useStats();
  if (error) return <Notice kind="error">{error}</Notice>;
  return (
    <>
      <PageHead title="İstatistik: özet" lead="Asistanın kaç mail işlediği, kaçını kendi cevapladığı ve kaçını size bıraktığı. Bunlar sayımdır; cevapların doğru olup olmadığını göstermez." />
      <PeriodTabs days={days} setDays={setDays} />
      {!s || !m ? <Loading /> : s.total === 0 ? <Empty title="Bu dönemde işlenen mail yok">Asistan mail işlemeye başlayınca burada özet görünür.</Empty> : <Body s={s} m={m} />}
    </>
  );
}

function Body({ s, m }: { s: Stats; m: Measure }) {
  const days = Object.entries(s.daily);
  const max = Math.max(...days.map(([, n]) => n), 1);
  return (
    <>
      <section className="cards" aria-label="Özet">
        <Stat label="İşlenen mail" value={m.mails} hint={`${m.needs_reply} tanesi cevap gerektirdi, ${m.totals.elenen} tanesi atlandı`} />
        <Stat label="Asistanın kendi cevapladığı" value={m.totals.otomatik} hint={`${m.needs_reply} cevap gereken mailden`} />
        <Stat label="Taslağa düşen" value={m.totals.taslak} hint="Onayınızı bekler ya da beklemişti" />
        <Stat label="Size kalan" value={m.totals.insana} hint="Görüşme sizde ya da cevapla birlikte size düştü" />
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

      <h2>Giden cevaplara sonradan ne oldu?</h2>
      <p className="help" style={{ marginTop: -4 }}>Dönemde hazırlanan cevapların bugünkü durumu. "İptal" ve "silindi", bir insanın o cevabı göndermediği anlamına gelir; nedenini bu sayım söylemez.</p>
      <div className="two">
        <div><h3>Asistanın otomatik gönderdikleri</h3><Fate rows={[["Gönderildi", m.fate.auto.sent], ["Siz iptal ettiniz", m.fate.auto.cancelled], ["Gönderim zamanını bekliyor", m.fate.auto.pending + m.fate.auto.sending], ["Gönderilemedi", m.fate.auto.failed], ["Giden kaydı yok", m.fate.auto.none]]} /></div>
        <div><h3>Taslak bırakılanlar</h3><Fate rows={[["Onaylandı ve gönderildi", m.fate.draft.sent], ["Silindi", m.fate.draft.cancelled], ["Hâlâ onay bekliyor", m.fate.draft.pending + m.fate.draft.sending], ["Gönderilemedi", m.fate.draft.failed], ["Giden kaydı yok", m.fate.draft.none]]} /></div>
      </div>
      <p className="help">Taslağı düzenleyip göndermeniz ayrıca sayılmaz; "onaylandı" taslağın olduğu gibi ya da düzenlenerek gittiğini ayırt etmez.</p>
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

function Fate({ rows }: { rows: [string, number][] }) {
  return (
    <Table><thead><tr><th></th><th className="num">Adet</th></tr></thead>
      <tbody>{rows.map(([k, n]) => <tr key={k}><td>{k}</td><td className="num">{n}</td></tr>)}</tbody></Table>
  );
}
