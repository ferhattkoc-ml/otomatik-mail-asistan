"use client";

import { Empty, Loading, Notice, PageHead, Table } from "@/components/ui";
import { INTENT_LABEL } from "@/lib/api";
import { PeriodTabs, useStats } from "@/lib/useStats";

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

export default function StatsTopics() {
  const { days, setDays, m, error } = useStats();
  if (error) return <Notice kind="error">{error}</Notice>;
  return (
    <>
      <PageHead title="İstatistik: konular ve nedenler" lead="Hangi konuların size en çok kaldığı ve asistanın bir maili neden size bıraktığı." />
      <PeriodTabs days={days} setDays={setDays} />
      {!m ? <Loading /> : (
        <>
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
      )}
    </>
  );
}
