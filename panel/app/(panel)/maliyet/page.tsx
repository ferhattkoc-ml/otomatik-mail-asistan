"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, PriceRow, send, TotalsRow, Unauthorized, Usage } from "@/lib/api";

const nf = new Intl.NumberFormat("tr-TR");

export default function CostPage() {
  const [days, setDays] = useState(30);
  const [u, setU] = useState<Usage | null>(null);
  const [prices, setPrices] = useState<PriceRow[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    try {
      const [usage, price] = await Promise.all([api<Usage>(`/api/usage?days=${days}`), api<PriceRow[]>("/api/pricing")]);
      setU(usage); setPrices(price);
    } catch (e) {
      if (e instanceof Unauthorized) window.location.href = "/login";
      else setError("Maliyet verisi alınamadı.");
    }
  }, [days]);
  useEffect(() => { void load(); }, [load]);

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setError(""); setMessage("");
    try {
      await send("PUT", `/api/pricing/${encodeURIComponent(String(f.get("model")).trim())}`, {
        input_per_mtok: String(f.get("input")), output_per_mtok: String(f.get("output")),
        cached_per_mtok: f.get("cached") ? String(f.get("cached")) : null, currency: String(f.get("currency") || "USD"),
      });
      setMessage("Fiyat kaydedildi; geçmiş çağrıların maliyeti de buna göre hesaplandı.");
      (e.target as HTMLFormElement).reset();
      await load();
    } catch { setError("Fiyat kaydedilemedi: sayıları kontrol edin."); }
  }

  async function remove(model: string) {
    setError(""); setMessage("");
    try { await send("DELETE", `/api/pricing/${encodeURIComponent(model)}`, {}); await load(); }
    catch { setError("Fiyat silinemedi."); }
  }

  if (!u) return error ? <p className="error" role="alert">{error}</p> : <p>Yükleniyor…</p>;
  const cur = u.currency && u.currency !== "karışık" ? ` ${u.currency}` : "";
  return (
    <>
      <h1>Maliyet</h1>
      <div className="tabs" role="group" aria-label="Dönem">
        {[7, 30, 90].map((d) => (
          <button key={d} className={days === d ? "tab on" : "tab"} aria-pressed={days === d} onClick={() => setDays(d)}>Son {d} gün</button>
        ))}
      </div>
      {message && <p className="ok" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}

      {u.total.unpriced_calls > 0 && (
        <p className="warn" role="status">
          {u.total.unpriced_calls} çağrının modeli için fiyat girilmemiş; bunlar maliyete katılmadı (0 sayılmadı). Aşağıdan fiyatı girin.
        </p>
      )}
      <section className="cards" aria-label="Özet">
        <div className="card"><div className="label">Toplam maliyet</div><div className="value">{u.total.cost}{cur}</div></div>
        <div className="card"><div className="label">Mail başına</div><div className="value">{u.cost_per_mail ?? "-"}{u.cost_per_mail ? cur : ""}</div><div className="hint">{u.mails} mail</div></div>
        <div className="card"><div className="label">Model çağrısı</div><div className="value">{nf.format(u.total.calls)}</div></div>
        <div className="card"><div className="label">Token</div><div className="value" style={{ fontSize: 20 }}>{nf.format(u.total.input_tokens)} giriş</div><div className="hint">{nf.format(u.total.output_tokens)} çıkış</div></div>
      </section>

      <div className="two">
        <div><h2>Katmana göre</h2><Breakdown rows={u.by_layer} cur={cur} /></div>
        <div><h2>Modele göre</h2><Breakdown rows={u.by_model} cur={cur} /></div>
      </div>
      <h2>Güne göre</h2>
      <Breakdown rows={u.by_day} cur={cur} />

      <h2>Model fiyatları</h2>
      <p className="hint">Fiyatlar 1 milyon token içindir; para birimi etiketi size aittir. Fiyatı girilmemiş model "fiyatsız çağrı" sayılır.</p>
      {prices.length > 0 && (
        <table><thead><tr><th>Model</th><th>Girdi</th><th>Çıktı</th><th>Önbellekli girdi</th><th>Birim</th><th></th></tr></thead>
          <tbody>{prices.map((p) => (
            <tr key={p.model}><td>{p.model}</td><td>{p.input_per_mtok}</td><td>{p.output_per_mtok}</td><td>{p.cached_per_mtok ?? "-"}</td><td>{p.currency}</td>
              <td><button onClick={() => remove(p.model)}>Sil</button></td></tr>
          ))}</tbody></table>
      )}
      <form onSubmit={save} className="card" style={{ marginTop: "var(--space-4)" }}>
        <div className="formgrid">
          <div className="field"><label htmlFor="m">Model adı</label><input id="m" name="model" required list="models" />
            <datalist id="models">{Object.keys(u.by_model).map((m) => <option key={m} value={m} />)}</datalist></div>
          <div className="field"><label htmlFor="i">Girdi</label><input id="i" name="input" required inputMode="decimal" /></div>
          <div className="field"><label htmlFor="o">Çıktı</label><input id="o" name="output" required inputMode="decimal" /></div>
          <div className="field"><label htmlFor="c">Önbellekli girdi (isteğe bağlı)</label><input id="c" name="cached" inputMode="decimal" /></div>
          <div className="field"><label htmlFor="cur">Birim</label><input id="cur" name="currency" defaultValue="USD" maxLength={5} /></div>
        </div>
        <button className="primary" type="submit">Fiyatı kaydet</button>
      </form>
    </>
  );
}

function Breakdown({ rows, cur }: { rows: Record<string, TotalsRow>; cur: string }) {
  const entries = Object.entries(rows);
  if (entries.length === 0) return <p className="empty">Bu dönemde model çağrısı yok.</p>;
  return (
    <table><thead><tr><th>Ad</th><th>Çağrı</th><th>Giriş</th><th>Çıkış</th><th>Maliyet</th></tr></thead>
      <tbody>{entries.map(([k, t]) => (
        <tr key={k}><td>{k}</td><td>{nf.format(t.calls)}</td><td>{nf.format(t.input_tokens)}</td><td>{nf.format(t.output_tokens)}</td>
          <td>{t.unpriced_calls === t.calls ? "fiyatsız" : `${t.cost}${cur}`}{t.unpriced_calls > 0 && t.unpriced_calls < t.calls ? " *" : ""}</td></tr>
      ))}</tbody></table>
  );
}
