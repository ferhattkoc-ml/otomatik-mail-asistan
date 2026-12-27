"use client";

import { useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, Table } from "@/components/ui";
import { api, ApiError, send, Unauthorized } from "@/lib/api";

type Customer = { id: number; name: string; matches: string[]; discount: string; prices_text: string; price_count: number };
type Form = { id: number | null; name: string; matches: string; discount: string; prices_text: string };
const EMPTY: Form = { id: null, name: "", matches: "", discount: "", prices_text: "" };

export default function CustomerPrices() {
  const [rows, setRows] = useState<Customer[] | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => api<Customer[]>("/api/customer-prices").then(setRows)
    .catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Müşteri tanımları alınamadı."); });
  useEffect(() => { void load(); }, []);

  if (!rows) return error ? <Notice kind="error">{error}</Notice> : <Loading />;

  const edit = (c: Customer) => { setMessage(""); setError(""); setForm({ id: c.id, name: c.name, matches: c.matches.join("\n"), discount: c.discount, prices_text: c.prices_text }); };
  const patch = (p: Partial<Form>) => setForm((f) => (f ? { ...f, ...p } : f));

  async function save() {
    if (!form) return;
    setBusy(true); setError(""); setMessage("");
    const body = { name: form.name, matches: form.matches.split(/[\n,;]+/).map((x) => x.trim()).filter(Boolean), discount: form.discount, prices_text: form.prices_text };
    try {
      if (form.id === null) await send("POST", "/api/customer-prices", body); else await send("PUT", `/api/customer-prices/${form.id}`, body);
      setForm(null); setMessage("Kaydedildi. Asistan bir sonraki turda yeni fiyatları kullanır."); await load();
    } catch (e) { setError(e instanceof ApiError && e.detail ? e.detail : "Kaydedilemedi."); }
    setBusy(false);
  }

  async function remove(c: Customer) {
    if (!confirm(`"${c.name}" tanımı silinsin mi? Bu müşteriler liste fiyatını görür.`)) return;
    setBusy(true); setError(""); setMessage("");
    try { await send("DELETE", `/api/customer-prices/${c.id}`, {}); setMessage("Silindi."); await load(); }
    catch { setError("Silinemedi."); }
    setBusy(false);
  }

  return (
    <>
      <PageHead title="Müşteri fiyatları"
        lead="Belirli müşterilere iskonto ya da ürün bazında özel fiyat tanımlayın. Asistan yalnız burada yazdığınız fiyatı söyler; pazarlık yapmaz, indirim sözü vermez. Gönderenin kimliği posta sunucusunca doğrulanamıyorsa özel fiyat gösterilmez, herkese liste fiyatı gider." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      <Notice kind="info" title="Nasıl çalışır?">
        Ürüne özel fiyat iskontodan önce gelir. Hesaplanan fiyat iki ondalığa yuvarlanır; toplam bu fiyatla hesaplanır. Fiyatın para birimi ve KDV durumu katalogdakiyle aynı kalır.
        Herkese açık posta alanları (gmail.com gibi) alan adıyla tanımlanamaz, tek tek adres yazılır. Posta sunucunuz doğrulama bilgisi (SPF, DKIM, DMARC) eklemiyorsa özel fiyat devreye girmez.
      </Notice>

      {form ? (
        <section className="card" aria-label="Müşteri tanımı">
          <h2 style={{ marginTop: 0 }}>{form.id === null ? "Yeni müşteri tanımı" : "Müşteri tanımını düzenle"}</h2>
          <label htmlFor="cp-name">Ad (yalnız burada görünür)</label>
          <input id="cp-name" value={form.name} maxLength={80} onChange={(e) => patch({ name: e.target.value })} />
          <label htmlFor="cp-matches">E-posta adresleri</label>
          <textarea id="cp-matches" rows={3} value={form.matches} onChange={(e) => patch({ matches: e.target.value })} placeholder={"ali@firma.com\n@firma.com"} />
          <div className="hint">Her satıra bir adres. Tüm bir şirketi tanımlamak için <code>@firma.com</code> yazın; tek bir adres alan adından önce gelir.</div>
          <label htmlFor="cp-discount">İskonto yüzdesi (isteğe bağlı)</label>
          <input id="cp-discount" value={form.discount} inputMode="decimal" style={{ maxWidth: 160 }} onChange={(e) => patch({ discount: e.target.value })} placeholder="10" />
          <div className="hint">Liste fiyatından düşülür. En çok %90.</div>
          <label htmlFor="cp-prices">Ürüne özel fiyatlar (isteğe bağlı)</label>
          <textarea id="cp-prices" rows={6} value={form.prices_text} onChange={(e) => patch({ prices_text: e.target.value })} placeholder={"V-0210;0,40\nV-0316;1,00"} />
          <div className="hint">Her satıra <code>ÜRÜNKODU;fiyat</code>. Fiyat, katalogdaki para birimi ve KDV durumuyla gösterilir.</div>
          <div className="actions">
            <button className="primary" disabled={busy || !form.name.trim()} onClick={save}>Kaydet</button>
            <button disabled={busy} onClick={() => { setForm(null); setError(""); }}>Vazgeç</button>
          </div>
        </section>
      ) : (
        <div className="actions"><button className="primary" onClick={() => { setMessage(""); setError(""); setForm({ ...EMPTY }); }}>Yeni müşteri tanımı</button></div>
      )}

      <h2>Tanımlı müşteriler</h2>
      {rows.length === 0 ? <Empty title="Henüz tanım yok">Tanım yoksa herkese liste fiyatı gider.</Empty> : (
        <Table>
          <thead><tr><th>Ad</th><th>Adresler</th><th className="num">İskonto</th><th className="num">Özel fiyat</th><th></th></tr></thead>
          <tbody>{rows.map((c) => (
            <tr key={c.id}>
              <td><strong>{c.name}</strong></td>
              <td>{c.matches.join(", ")}</td>
              <td className="num">{c.discount ? `%${c.discount.replace(".", ",")}` : "-"}</td>
              <td className="num">{c.price_count || "-"}</td>
              <td className="num"><button className="small" disabled={busy} onClick={() => edit(c)}>Düzenle</button> <button className="small danger" disabled={busy} onClick={() => remove(c)}>Sil</button></td>
            </tr>
          ))}</tbody>
        </Table>
      )}
    </>
  );
}
