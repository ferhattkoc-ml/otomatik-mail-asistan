"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, Stat, Table } from "@/components/ui";
import { api, PriceRow, send, TotalsRow, Unauthorized, Usage } from "@/lib/api";

const nf = new Intl.NumberFormat("tr-TR");
/** Küçük tutarları okunur yazar: 0.0019953 USD yerine $0,0020. Para birimi bilinmiyorsa ham değer. */
function money(value: string, cur: string): string {
  const code = cur.trim();
  const n = Number(value);
  if (!code || !Number.isFinite(n)) return `${value}${cur}`;
  try { return new Intl.NumberFormat("tr-TR", { style: "currency", currency: code, minimumFractionDigits: 2, maximumFractionDigits: n < 0.1 ? 4 : 2 }).format(n); }
  catch { return `${value}${cur}`; }
}
const LAYER: Record<string, string> = { anlama: "Maili anlama", cila: "Cevap üslubu düzeltme" };

export default function CostPage() {
  const [days, setDays] = useState(30);
  const [u, setU] = useState<Usage | null>(null);
  const [prices, setPrices] = useState<PriceRow[]>([]);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [usage, price] = await Promise.all([api<Usage>(`/api/usage?days=${days}`), api<PriceRow[]>("/api/pricing")]);
      setU(usage); setPrices(price);
    } catch (e) { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Maliyet verisi alınamadı."); }
  }, [days]);
  useEffect(() => { void load(); }, [load]);

  if (!u) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const cur = u.currency && u.currency !== "karışık" ? ` ${u.currency}` : "";
  const unpriced = u.total.unpriced_calls > 0;
  return (
    <>
      <PageHead title="Maliyet" lead="Yapay zekâ servisinin bu dönemde kaç mail için ne kadar kullanıldığı. Bilinen modellerin fiyatı resmî sayfalardan otomatik uygulanır (USD). Yalnız listede olmayan modeller için fiyatı kendiniz girersiniz." />
      <div className="tabs" role="group" aria-label="Dönem">
        {[7, 30, 90].map((d) => <button key={d} className={days === d ? "tab on" : "tab"} aria-pressed={days === d} onClick={() => setDays(d)}>Son {d} gün</button>)}
      </div>
      {error && <Notice kind="error">{error}</Notice>}
      {unpriced && (
        <Notice kind="warn" title="Tutar hesaplanamıyor: model fiyatı girilmemiş">
          {u.total.unpriced_calls} çağrının modeli için fiyat yok; aşağıdaki tutarlar eksik görünür. <Link href="/maliyet/fiyat">Fiyatı girin →</Link>
        </Notice>
      )}
      <section className="cards" aria-label="Özet">
        <Stat label="Toplam maliyet" value={unpriced && u.total.cost === "0" ? "—" : money(u.total.cost, cur)} hint={unpriced ? "fiyat girilince hesaplanır" : undefined} />
        <Stat label="Mail başına" value={u.cost_per_mail ? money(u.cost_per_mail, cur) : "—"} hint={`${u.mails} mail işlendi`} />
        <Stat label="Yapay zekâ çağrısı" value={nf.format(u.total.calls)} />
        <Stat label="Okunan / yazılan metin birimi (token)" value={<span style={{ fontSize: 22 }}>{nf.format(u.total.input_tokens)}</span>} hint={`${nf.format(u.total.output_tokens)} yazılan`} />
      </section>

      <div className="two aligned">
        <div><h2>Hangi iş için?</h2><Breakdown rows={u.by_layer} cur={cur} label={(k) => LAYER[k] ?? k} /></div>
        <div><h2>Hangi model?</h2><Breakdown rows={u.by_model} cur={cur} /><p className="help" style={{ marginTop: 8 }}>Kullanılacak modeli (ve iş başına model seçimini) <Link href="/ayarlar/model">Ayarlar, Yapay zekâ servisi</Link> sayfasından değiştirirsiniz.</p></div>
      </div>
      <h2>Günlük döküm</h2>
      <Breakdown rows={u.by_day} cur={cur} />

      {prices.length === 0 ? (
        <p className="help" style={{ marginTop: 24 }}>Listede olmayan bir model mi kullanıyorsunuz? <Link href="/maliyet/fiyat">Fiyatını elle girin →</Link></p>
      ) : (
        <>
          <h2>Elle girilen fiyatlar</h2>
          <p className="help" style={{ marginTop: -4 }}>Katalogdaki modeller için fiyat girmeniz gerekmez. Burası, listede olmayan modeller ya da özel anlaşmalı fiyatlar içindir (1 milyon metin birimi (token) için girdi ve çıktı).</p>
          <Table><thead><tr><th>Model</th><th className="num">Girdi</th><th className="num">Çıktı</th><th>Birim</th><th></th></tr></thead>
            <tbody>{prices.map((p) => (
              <tr key={p.model}><td>{p.model}</td><td className="num">{p.input_per_mtok}</td><td className="num">{p.output_per_mtok}</td><td>{p.currency}</td>
                <td className="num"><div className="actions" style={{ margin: 0, justifyContent: "flex-end" }}>
                  <Link className="btn small" href={`/maliyet/fiyat?model=${encodeURIComponent(p.model)}`}>Düzenle</Link>
                  <button className="small danger" onClick={() => confirm(`${p.model} fiyatı silinsin mi?`) && send("DELETE", `/api/pricing/${encodeURIComponent(p.model)}`, {}).then(load).catch(() => setError("Fiyat silinemedi."))}>Sil</button></div></td></tr>
            ))}</tbody></Table>
          <div className="actions"><Link className="btn" href="/maliyet/fiyat">Başka model için fiyat ekle</Link></div>
        </>
      )}
    </>
  );
}

function Breakdown({ rows, cur, label = (k: string) => k }: { rows: Record<string, TotalsRow>; cur: string; label?: (k: string) => string }) {
  const entries = Object.entries(rows);
  if (entries.length === 0) return <Empty title="Bu dönemde çağrı yok" />;
  return (
    <Table className="breakdown"><thead><tr><th></th><th className="num">Çağrı</th><th className="num" title="Okunan ve yazılan metin birimi (token)">Metin birimi</th><th className="num">Maliyet</th></tr></thead>
      <tbody>{entries.map(([k, t]) => (
        <tr key={k}><td>{label(k)}</td><td className="num">{nf.format(t.calls)}</td><td className="num">{nf.format(t.input_tokens + t.output_tokens)}</td>
          <td className="num">{t.unpriced_calls === t.calls ? <span className="hint">fiyat yok</span> : money(t.cost, cur)}{t.unpriced_calls > 0 && t.unpriced_calls < t.calls ? " *" : ""}</td></tr>
      ))}</tbody></Table>
  );
}
