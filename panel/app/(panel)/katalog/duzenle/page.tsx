"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { FormEvent, Suspense, useEffect, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { api, CatalogItem, CatalogState, send, Unauthorized } from "@/lib/api";

function Edit() {
  const code = useSearchParams().get("kod") ?? "";
  const router = useRouter();
  const [item, setItem] = useState<CatalogItem | null>(null);
  const [state, setState] = useState<CatalogState | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    Promise.all([api<CatalogItem[]>(`/api/catalog/items?q=${encodeURIComponent(code)}`), api<CatalogState>("/api/catalog")])
      .then(([items, s]) => { setItem(items.find((i) => i.code === code) ?? null); setState(s); if (!items.some((i) => i.code === code)) setError("Bu ürün katalogda bulunamadı."); })
      .catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Ürün alınamadı."); });
  }, [code]);

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body: Record<string, string> = {};
    if (f.get("stock") !== null && String(f.get("stock")).trim() !== "") body.stock = String(f.get("stock")).trim();
    if (f.get("price") !== null && String(f.get("price")).trim() !== "") body.price = String(f.get("price")).trim();
    if (!Object.keys(body).length) { setError("Değiştirmek için stok veya fiyat yazın."); return; }
    setBusy(true); setError("");
    try {
      await send("PUT", `/api/catalog/items/${encodeURIComponent(code)}`, body);
      router.push(`/katalog?ok=${encodeURIComponent(`${code} güncellendi. Yeni katalog sürümü oluştu; gerekirse geri dönebilirsiniz.`)}`);
    } catch { setError("Kaydedilemedi. Değerleri kontrol edin (fiyat ve stok sayı olmalı)."); setBusy(false); }
  }

  if (!item || !state) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  return (
    <>
      <PageHead back={{ href: "/katalog", label: "Katalog" }} title={`${item.code} düzenle`}
        lead="Yalnız stok ve fiyat buradan değiştirilir. Diğer özellikleri değiştirmek için CSV dosyasını güncelleyip yeniden yükleyin." />
      {error && <Notice kind="error">{error}</Notice>}
      <div className="split">
        <div className="card">
          <h3>Ürün</h3>
          <table style={{ border: 0 }}><tbody>
            {Object.entries(item.values).filter(([, v]) => v !== null).map(([k, v]) => <tr key={k}><td style={{ color: "var(--text-muted)", padding: "6px 0" }}>{k.replace(/_/g, " ")}</td><td style={{ padding: "6px 0" }}>{String(v)}</td></tr>)}
            <tr><td style={{ color: "var(--text-muted)", padding: "6px 0" }}>Son güncelleme</td><td style={{ padding: "6px 0" }}>{item.updated ?? "-"}</td></tr>
          </tbody></table>
        </div>
        <form className="card" onSubmit={save}>
          <h3>Değişiklik</h3>
          {state.has_stock && <div className="field"><label htmlFor="stock">Stok adedi</label>
            <input id="stock" name="stock" inputMode="numeric" placeholder={`şu an ${item.stock ?? "-"}`} />
            <p className="help">Boş bırakırsanız stok değişmez. Tükendiyse 0 yazın.</p></div>}
          {state.has_price && <div className="field"><label htmlFor="price">Birim fiyat {item.price ? `(${item.price.currency})` : ""}</label>
            <input id="price" name="price" inputMode="decimal" placeholder={`şu an ${item.price?.amount ?? "-"}`} />
            <p className="help">Boş bırakırsanız fiyat değişmez. Ondalık için virgül veya nokta.</p></div>}
          <div className="actions" style={{ marginTop: 0 }}>
            <button className="primary" type="submit" disabled={busy}>Kaydet</button>
            <button type="button" onClick={() => router.push("/katalog")}>Vazgeç</button>
          </div>
        </form>
      </div>
    </>
  );
}

export default function EditItemPage() { return <Suspense fallback={<Loading />}><Edit /></Suspense>; }
