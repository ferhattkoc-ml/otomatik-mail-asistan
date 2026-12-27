"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { FormEvent, Suspense, useEffect, useState } from "react";
import { Loading, Notice, PageHead, Stat } from "@/components/ui";
import { api, cap, CatalogItem, CatalogState, send, Unauthorized } from "@/lib/api";

function Edit() {
  const code = useSearchParams().get("kod") ?? "";
  const router = useRouter();
  const [item, setItem] = useState<CatalogItem | null>(null);
  const [state, setState] = useState<CatalogState | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [stockText, setStockText] = useState("");
  const [priceText, setPriceText] = useState("");

  useEffect(() => {
    Promise.all([api<CatalogItem[]>(`/api/catalog/items?q=${encodeURIComponent(code)}`), api<CatalogState>("/api/catalog")])
      .then(([items, s]) => { setItem(items.find((i) => i.code === code) ?? null); setState(s); if (!items.some((i) => i.code === code)) setError("Bu ürün katalogda bulunamadı."); })
      .catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Ürün alınamadı."); });
  }, [code]);

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const body: Record<string, string> = {};
    if (stockText.trim() !== "") body.stock = stockText.trim();
    if (priceText.trim() !== "") body.price = priceText.trim();
    if (!Object.keys(body).length) { setError("Değiştirmek için stok veya fiyat yazın."); return; }
    setBusy(true); setError("");
    try {
      await send("PUT", `/api/catalog/items/${encodeURIComponent(code)}`, body);
      router.push(`/katalog?ok=${encodeURIComponent(`${code} güncellendi. Yeni katalog sürümü oluştu; gerekirse geri dönebilirsiniz.`)}`);
    } catch { setError("Kaydedilemedi. Değerleri kontrol edin (fiyat ve stok sayı olmalı)."); setBusy(false); }
  }

  if (!item || !state) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const cols = state.columns.filter((c) => c.kind === "text" || c.kind === "number");
  const tr = (n: number, min = 0, max = 4) => n.toLocaleString("tr-TR", { minimumFractionDigits: min, maximumFractionDigits: max });
  const money = (amount: string) => `${tr(Number(amount), 2)} ${item.price?.currency ?? ""}${item.price?.vat_status === "haric" ? " + KDV" : ""}`;
  const newStock = Number(stockText.replace(",", "."));
  const newPrice = Number(priceText.replace(",", "."));
  const stockChanged = stockText.trim() !== "" && Number.isFinite(newStock);
  const priceChanged = priceText.trim() !== "" && Number.isFinite(newPrice);
  return (
    <>
      <PageHead back={{ href: "/katalog", label: "Katalog" }} title={item.code}
        lead="Yalnız stok ve fiyat buradan değiştirilir. Diğer özellikleri değiştirmek için CSV dosyasını güncelleyip yeniden yükleyin." />
      {error && <Notice kind="error">{error}</Notice>}

      <section className="cards" aria-label="Güncel durum">
        {state.has_stock && <Stat label="Stok" value={item.stock === null ? "—" : item.stock === 0 ? <span style={{ color: "var(--danger)" }}>Tükendi</span> : tr(item.stock, 0, 3)} hint={item.stock === null ? "stok bilinmiyor" : "şu anki adet"} />}
        {state.has_price && <Stat label="Birim fiyat" value={<span style={{ fontSize: 24 }}>{item.price ? money(item.price.amount) : "—"}</span>} hint="şu anki fiyat" />}
        <Stat label="Son güncelleme" value={<span style={{ fontSize: 20 }}>{item.updated ?? "—"}</span>} hint="bu kaydın tarihi" />
      </section>

      <div className="editgrid">
        <div className="card">
          <h3>Ürün özellikleri</h3>
          <dl className="proplist">
            {cols.map((c) => (
              <div key={c.name}><dt>{c.label}</dt><dd>{item.values[c.name] === null || item.values[c.name] === undefined || item.values[c.name] === "" ? <span className="muted">—</span> : cap(item.values[c.name])}</dd></div>
            ))}
          </dl>
        </div>
        <form className="card" onSubmit={save}>
          <h3>Değişiklik</h3>
          {state.has_stock && <div className="field"><label htmlFor="stock">Yeni stok adedi</label>
            <input id="stock" name="stock" inputMode="numeric" value={stockText} onChange={(e) => setStockText(e.target.value)} placeholder={`şu an ${item.stock === null ? "—" : tr(item.stock, 0, 3)}`} />
            <p className="help">{stockChanged && item.stock !== null ? <><strong>{tr(item.stock, 0, 3)} → {tr(newStock, 0, 3)}</strong> · </> : null}Boş bırakırsanız stok değişmez. Tükendiyse 0 yazın.</p></div>}
          {state.has_price && <div className="field"><label htmlFor="price">Yeni birim fiyat {item.price ? `(${item.price.currency})` : ""}</label>
            <input id="price" name="price" inputMode="decimal" value={priceText} onChange={(e) => setPriceText(e.target.value)} placeholder={`şu an ${item.price ? tr(Number(item.price.amount), 2) : "—"}`} />
            <p className="help">{priceChanged && item.price ? <><strong>{tr(Number(item.price.amount), 2)} → {tr(newPrice, 2)}</strong> · </> : null}Boş bırakırsanız fiyat değişmez. Ondalık için virgül veya nokta.</p></div>}
          <div className="actions" style={{ marginTop: 0 }}>
            <button className="primary" type="submit" disabled={busy}>{busy ? "Kaydediliyor…" : "Kaydet"}</button>
            <button type="button" onClick={() => router.push("/katalog")}>Vazgeç</button>
          </div>
          <p className="help">Her kayıt yeni bir katalog sürümü oluşturur; yanlışlık olursa sürüm geçmişinden geri dönebilirsiniz.</p>
        </form>
      </div>
    </>
  );
}

export default function EditItemPage() { return <Suspense fallback={<Loading />}><Edit /></Suspense>; }
