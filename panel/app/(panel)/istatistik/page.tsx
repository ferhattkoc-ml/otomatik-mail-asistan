"use client";

import { useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, Stat, Table } from "@/components/ui";
import { api, INTENT_LABEL, Measure, RESULT_LABEL, Stats, Unauthorized, Weekly } from "@/lib/api";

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
  const [m, setM] = useState<Measure | null>(null);
  const [w, setW] = useState<Weekly | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    setS(null); setM(null);
    Promise.all([api<Stats>(`/api/stats?days=${days}`), api<Measure>(`/api/measure?days=${days}`)]).then(([a, b]) => { setS(a); setM(b); }).catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("İstatistikler alınamadı."); });
  }, [days]);
  useEffect(() => { api<Weekly>("/api/measure/weekly").then(setW).catch(() => setW(null)); }, []);
  if (error) return <Notice kind="error">{error}</Notice>;
  return (
    <>
      <PageHead title="İstatistik" lead="Asistanın kaç mail işlediği, kaçını kendi cevapladığı ve kaçını size bıraktığı. Bunlar sayımdır; cevapların doğru olup olmadığını göstermez." />
      <div className="tabs" role="group" aria-label="Dönem">
        {[7, 30, 90].map((d) => <button key={d} className={days === d ? "tab on" : "tab"} aria-pressed={days === d} onClick={() => setDays(d)}>Son {d} gün</button>)}
      </div>
      {w && (
        <section className="card" aria-label="Geçen haftanın özeti">
          <h2 style={{ marginTop: 0 }}>Geçen hafta ({w.start.slice(8)}.{w.start.slice(5, 7)} - {w.end.slice(8)}.{w.end.slice(5, 7)})</h2>
          <p style={{ whiteSpace: "pre-line", margin: 0 }}>{w.text.split("\n").slice(1).join("\n")}</p>
          <p className="help" style={{ marginBottom: 0 }}>
            {w.enabled ? "Bu özet her hafta bildirim webhook'unuza da gönderilir." : "İsterseniz bu özet her hafta Slack gibi bir yere gönderilir: Ayarlar, Bildirimler."}
            {w.last && <> Son gönderim: {w.last}</>}
          </p>
        </section>
      )}
      {!s ? <Loading /> : s.total === 0 || !m ? <Empty title="Bu dönemde işlenen mail yok">Asistan mail işlemeye başlayınca burada özet görünür.</Empty> : <Body s={s} m={m} />}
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

      <h2>Hangi konular size en çok kaldı?</h2>
      {m.topics.length === 0 ? <Empty title="Kayıt yok" /> : (
        <Table><thead><tr><th>Konu</th><th className="num">Toplam</th><th className="num">Asistan cevapladı</th><th className="num">Taslak</th><th className="num">Size kaldı</th></tr></thead>
          <tbody>{m.topics.map((t) => <tr key={t.intent}><td>{INTENT_LABEL[t.intent] ?? t.intent}</td><td className="num">{t.total}</td><td className="num">{t.otomatik}</td><td className="num">{t.taslak}</td><td className="num">{t.insana}</td></tr>)}</tbody></Table>
      )}

      <h2>Asistan neden size bıraktı?</h2>
      {m.reasons.length === 0 ? <Empty title="Kayıt yok" /> : (
        <Table><thead><tr><th>Neden</th><th className="num">Adet</th></tr></thead>
          <tbody>{m.reasons.map((r) => <tr key={r.reason}><td>{reason(r.reason)}</td><td className="num">{r.count}</td></tr>)}</tbody></Table>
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

function Fate({ rows }: { rows: [string, number][] }) {
  return (
    <Table><thead><tr><th></th><th className="num">Adet</th></tr></thead>
      <tbody>{rows.map(([k, n]) => <tr key={k}><td>{k}</td><td className="num">{n}</td></tr>)}</tbody></Table>
  );
}
