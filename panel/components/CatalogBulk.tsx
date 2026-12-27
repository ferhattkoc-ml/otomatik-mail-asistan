"use client";

import { useMemo, useState } from "react";
import { Notice, SidePanel } from "@/components/ui";
import { CatalogItem, send } from "@/lib/api";

type Kind = "price" | "stock";
type Mode = "percent" | "set" | "add";
type Row = { item: CatalogItem; before: string; after: string; body: { stock?: string; price?: string } };

const trNum = (n: number, d = 2, min = 0) => n.toLocaleString("tr-TR", { minimumFractionDigits: min, maximumFractionDigits: d });

function parse(text: string): number | null {
  const t = text.trim().replace(/\s/g, "");
  if (!t) return null;
  const n = Number(t.includes(",") ? t.replace(/\./g, "").replace(",", ".") : t);
  return Number.isFinite(n) ? n : null;
}

/** Seçili ürünlerin fiyat ya da stoğunu tek sürümde değiştirir. Uygulamadan önce eski → yeni önizlemesi gösterilir. */
export function BulkEdit({ items, kind, onClose, onDone }: { items: CatalogItem[]; kind: Kind; onClose: () => void; onDone: (msg: string) => void }) {
  const [mode, setMode] = useState<Mode>(kind === "price" ? "percent" : "set");
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const n = parse(value);

  const { rows, skipped, problem } = useMemo(() => {
    const rows: Row[] = []; let skipped = 0; let problem = "";
    if (n === null) return { rows, skipped, problem: "" };
    for (const item of items) {
      if (kind === "price") {
        if (!item.price) { skipped++; continue; }
        const old = Number(item.price.amount);
        const next = mode === "percent" ? Math.round(old * (1 + n / 100) * 100) / 100 : n;
        if (!(next > 0)) { problem = "Hesaplanan fiyat sıfır ya da negatif olamaz."; break; }
        rows.push({ item, before: `${trNum(old, 4, 2)} ${item.price.currency}`, after: `${trNum(next, 4, 2)} ${item.price.currency}`, body: { price: String(next) } });
      } else {
        const old = item.stock;
        if (mode === "add" && old === null) { skipped++; continue; }
        const next = mode === "add" ? Math.max(0, (old ?? 0) + n) : n;
        if (next < 0) { problem = "Stok negatif olamaz."; break; }
        rows.push({ item, before: old === null ? "—" : trNum(old, 3), after: trNum(next, 3), body: { stock: String(next) } });
      }
    }
    return { rows, skipped, problem };
  }, [items, kind, mode, n]);

  async function apply() {
    setBusy(true); setError("");
    const what = kind === "price" ? (mode === "percent" ? `fiyat %${value} değişti` : `fiyat ${value} yapıldı`) : (mode === "set" ? `stok ${value} yapıldı` : `stok ${value} eklendi`);
    try {
      await send("POST", "/api/catalog/items/bulk", { changes: rows.map((r) => ({ code: r.item.code, ...r.body })), note: `toplu düzenleme: ${what} (${rows.length} ürün)` });
      onDone(`${rows.length} ürün güncellendi (${what}). Tek bir yeni katalog sürümü oluştu; gerekirse sürüm geçmişinden geri dönebilirsiniz.`);
    } catch (e) { setError(e instanceof Error ? e.message : "Uygulanamadı."); setBusy(false); }
  }

  const modes: [Mode, string][] = kind === "price" ? [["percent", "Yüzde olarak artır / azalt"], ["set", "Hepsine aynı fiyatı yaz"]] : [["set", "Hepsini şu değere ayarla"], ["add", "Şu kadar ekle (eksi yazarsanız çıkarır)"]];
  const unit = kind === "price" ? (mode === "percent" ? "Yüzde (indirim için eksi yazın, örn. -5)" : "Yeni birim fiyat") : (mode === "set" ? "Yeni stok adedi (tükendi için 0)" : "Eklenecek adet");
  return (
    <SidePanel title={kind === "price" ? "Toplu fiyat düzenle" : "Toplu stok düzenle"} subtitle={`${items.length} ürün seçili`} onClose={onClose}>
      <div className="field">
        <label htmlFor="bulk-mode">Ne yapılsın?</label>
        <select id="bulk-mode" value={mode} onChange={(e) => { setMode(e.target.value as Mode); setValue(""); }}>
          {modes.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </div>
      <div className="field">
        <label htmlFor="bulk-val">{unit}</label>
        <input id="bulk-val" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} autoFocus />
        <p className="help">Ondalık için virgül ya da nokta kullanabilirsiniz.</p>
      </div>
      {problem && <Notice kind="error">{problem}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      {n === null && value.trim() !== "" && <Notice kind="error">Geçerli bir sayı yazın.</Notice>}
      {rows.length > 0 && !problem && (
        <>
          <h3>Önizleme</h3>
          <div className="tablewrap"><table>
            <thead><tr><th>Kod</th><th className="num">Şimdi</th><th className="num">Sonra</th></tr></thead>
            <tbody>{rows.slice(0, 12).map((r) => <tr key={r.item.code}><td><strong>{r.item.code}</strong></td><td className="num">{r.before}</td><td className="num"><strong>{r.after}</strong></td></tr>)}</tbody>
          </table></div>
          {rows.length > 12 && <p className="help">… ve {rows.length - 12} ürün daha.</p>}
          {skipped > 0 && <p className="help">{skipped} ürün atlanacak ({kind === "price" ? "fiyatı yok" : "stoğu bilinmiyor"}).</p>}
          <div className="actions">
            <button className="primary" disabled={busy} onClick={apply}>{busy ? "Uygulanıyor…" : `${rows.length} ürüne uygula`}</button>
            <button disabled={busy} onClick={onClose}>Vazgeç</button>
          </div>
          <p className="help">Hepsi tek seferde uygulanır; biri geçersizse hiçbiri değişmez.</p>
        </>
      )}
    </SidePanel>
  );
}
