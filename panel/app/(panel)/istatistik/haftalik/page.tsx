"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, Stat, Table } from "@/components/ui";
import { api, Unauthorized, Weekly } from "@/lib/api";

const INTENT: Record<string, string> = { stok_ozellik: "Stok / özellik", fiyat: "Fiyat", adet_teklif: "Adet / teklif", genel_bilgi: "Genel bilgi", sikayet: "Şikayet", diger: "Diğer", "-": "Anlaşılmayan" };
const dm = (iso: string) => `${iso.slice(8)}.${iso.slice(5, 7)}`;

function delta(now: number, prev: number): string {
  if (now === prev) return prev === 0 ? "" : "önceki haftayla aynı";
  return `önceki hafta ${prev} (${now > prev ? "+" : ""}${now - prev})`;
}

/** Excel'in doğru açması için BOM'lu, noktalı virgül ayraçlı CSV. */
function csv(w: Weekly): string {
  const c = w.current, p = w.previous, f = c.fate;
  const rows: (string | number)[][] = [
    ["Posta Asistan haftalık özet", `${dm(w.start)} - ${dm(w.end)}.${w.end.slice(0, 4)}`], [],
    ["Ölçü", "Bu hafta", "Önceki hafta"],
    ["İşlenen mail", c.mails, p.mails], ["Cevap gereken", c.needs_reply, p.needs_reply], ["Atlanan", c.totals.elenen, p.totals.elenen],
    ["Asistanın kendi cevapladığı", c.totals.otomatik, p.totals.otomatik], ["Taslağa düşen", c.totals.taslak, p.totals.taslak], ["Size kalan", c.totals.insana, p.totals.insana], [],
    ["Giden cevaplar", "Adet"],
    ["Otomatik cevap: gitti", f.auto.sent ?? 0], ["Otomatik cevap: iptal ettiniz", f.auto.cancelled ?? 0],
    ["Taslak: onaylanıp gitti", f.draft.sent ?? 0], ["Taslak: silindi", f.draft.cancelled ?? 0], ["Taslak: onay bekliyor", (f.draft.pending ?? 0) + (f.draft.sending ?? 0)], [],
    ["Konu", "Toplam", "Asistan cevapladı", "Taslak", "Size kaldı"],
    ...c.topics.map((t) => [INTENT[t.intent] ?? t.intent, t.total, t.otomatik, t.taslak, t.insana]), [],
    ["Not", "Bunlar sayımdır; cevapların doğru olup olmadığını göstermez."],
  ];
  const cell = (v: string | number) => `"${String(v).replace(/"/g, '""')}"`;
  return "\uFEFF" + rows.map((r) => r.map(cell).join(";")).join("\r\n");
}

/** Tarayıcının yazdırma penceresi açılır; "PDF olarak kaydet" seçilince dosya adı özetin adı olur. */
function savePdf(w: Weekly) {
  const old = document.title;
  document.title = `haftalik-ozet-${w.start}`;
  const restore = () => { document.title = old; window.removeEventListener("afterprint", restore); };
  window.addEventListener("afterprint", restore);
  window.print();
}

function download(w: Weekly) {
  const url = URL.createObjectURL(new Blob([csv(w)], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url; a.download = `haftalik-ozet-${w.start}.csv`; a.click();
  URL.revokeObjectURL(url);
}

export default function StatsWeekly() {
  const [w, setW] = useState<Weekly | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Weekly>("/api/measure/weekly").then(setW).catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Haftalık özet alınamadı."); });
  }, []);
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!w) return <Loading />;
  const c = w.current, p = w.previous, f = c.fate;
  const kept = c.topics.filter((t) => t.taslak + t.insana > 0).slice(0, 5);
  return (
    <>
      <PageHead title="Haftalık özet" lead={`Geçen hafta (${dm(w.start)} - ${dm(w.end)}) sayılarla. İsterseniz her hafta bir bildirim adresine de gönderilir.`} />
      {c.mails === 0 ? <Empty title="Geçen hafta işlenen mail yok">Mail geldikçe özet burada oluşur.</Empty> : (
        <>
          <div className="actions" style={{ marginTop: 0 }}>
            <button className="primary" onClick={() => savePdf(w)}>PDF olarak indir</button>
            <button onClick={() => download(w)}>Excel olarak indir</button>
          </div>
          <p className="help noprint" style={{ marginTop: -8 }}>PDF için açılan pencerede hedef olarak &quot;PDF olarak kaydet&quot; seçin.</p>
          <p className="print-only" style={{ margin: "0 0 12px" }}><strong>Posta Asistan haftalık özet</strong>, {dm(w.start)} - {dm(w.end)}.{w.end.slice(0, 4)}</p>
          <section className="cards" aria-label="Geçen haftanın sayıları">
            <Stat label="İşlenen mail" value={c.mails} hint={delta(c.mails, p.mails) || `${c.needs_reply} tanesi cevap gerektirdi`} />
            <Stat label="Asistanın cevapladığı" value={c.totals.otomatik} hint={delta(c.totals.otomatik, p.totals.otomatik)} />
            <Stat label="Taslağa düşen" value={c.totals.taslak} hint={delta(c.totals.taslak, p.totals.taslak)} />
            <Stat label="Size kalan" value={c.totals.insana} hint={delta(c.totals.insana, p.totals.insana)} tone={c.totals.insana > 0 ? "accent" : undefined} />
          </section>

          <h2>Giden cevaplar</h2>
          <Table>
            <thead><tr><th>Cevap türü</th><th className="num">Gitti</th><th className="num">İptal / silindi</th><th className="num">Onay bekliyor</th></tr></thead>
            <tbody>
              <tr><td>Asistanın kendi cevapları</td><td className="num">{f.auto.sent ?? 0}</td><td className="num">{f.auto.cancelled ?? 0}</td><td className="num">-</td></tr>
              <tr><td>Taslaklar</td><td className="num">{f.draft.sent ?? 0}</td><td className="num">{f.draft.cancelled ?? 0}</td><td className="num">{(f.draft.pending ?? 0) + (f.draft.sending ?? 0)}</td></tr>
            </tbody>
          </Table>

          {kept.length > 0 && (
            <>
              <h2>Size en çok kalan konular</h2>
              <Table>
                <thead><tr><th>Konu</th><th className="num">Size kalan</th><th className="num">Toplam mail</th></tr></thead>
                <tbody>{kept.map((t) => <tr key={t.intent}><td>{INTENT[t.intent] ?? t.intent}</td><td className="num">{t.taslak + t.insana}</td><td className="num">{t.total}</td></tr>)}</tbody>
              </Table>
            </>
          )}
          <p className="help">Bunlar sayımdır; cevapların doğru olup olmadığını göstermez.</p>
        </>
      )}
      <p className="help noprint">
        {w.enabled ? "Bu özet her hafta bildirim adresinize de gönderilir." : <>İsterseniz bu özet her hafta bir bildirim adresine gönderilir: <Link href="/ayarlar/bildirim">Ayarlar, Bildirimler</Link>.</>}
        {w.last && <> Son gönderim: {w.last}</>}
      </p>
    </>
  );
}
