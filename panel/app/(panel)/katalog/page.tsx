"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Empty, Loading, Notice, PageHead, Stat, Table } from "@/components/ui";
import { api, CatalogItem, CatalogState, send, Unauthorized } from "@/lib/api";

export default function CatalogPage() {
  const [state, setState] = useState<CatalogState | null>(null);
  const [items, setItems] = useState<CatalogItem[]>([]);
  const [query, setQuery] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [stockFilter, setStockFilter] = useState("");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 }>({ key: "code", dir: 1 });
  const [limit, setLimit] = useState(100);

  const load = useCallback(async () => {
    try {
      const [s, i] = await Promise.all([api<CatalogState>("/api/catalog"), api<CatalogItem[]>(`/api/catalog/items?q=${encodeURIComponent(query)}`)]);
      setState(s); setItems(i);
    } catch (e) {
      if (e instanceof Unauthorized) window.location.href = "/login";
      else setError("Katalog alınamadı (bu sunucuda katalog yönetimi kapalı olabilir).");
    }
  }, [query]);
  useEffect(() => {
    void load();
    const ok = new URLSearchParams(window.location.search).get("ok");
    if (ok) setMessage(ok);
  }, [load]);

  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true); setError(""); setMessage("");
    try { await action(); setMessage(done); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "İşlem başarısız."); }
    setBusy(false);
  }

  const specCols = useMemo(() => (state?.columns ?? []).filter((c) => c.kind === "text" || c.kind === "number"), [state]);
  // Az çeşitli metin sütunları (tür, malzeme gibi) için açılır süzgeç seçenekleri
  const choices = useMemo(() => {
    const out: Record<string, string[]> = {};
    for (const c of specCols) {
      if (c.kind !== "text") continue;
      const vals = [...new Set(items.map((i) => i.values[c.name]).filter((v) => v !== null && v !== undefined && v !== "").map(String))].sort((x, y) => x.localeCompare(y, "tr"));
      if (vals.length >= 2 && vals.length <= 12) out[c.name] = vals;
    }
    return out;
  }, [items, specCols]);
  const shown = useMemo(() => {
    const val = (i: CatalogItem): string | number => {
      if (sort.key === "code") return i.code;
      if (sort.key === "stock") return i.stock ?? -1;
      if (sort.key === "price") return i.price ? Number(i.price.amount) : -1;
      if (sort.key === "updated") return i.updated ?? "";
      const v = i.values[sort.key];
      return v === null || v === undefined ? "" : v;
    };
    const rows = items.filter((i) => {
      if (stockFilter === "var" && !(i.stock !== null && i.stock > 0)) return false;
      if (stockFilter === "yok" && i.stock !== 0) return false;
      if (stockFilter === "bilinmiyor" && i.stock !== null) return false;
      return Object.entries(filters).every(([k, f]) => !f || String(i.values[k] ?? "") === f);
    });
    return rows.sort((x, y) => {
      const a = val(x), b = val(y);
      const c = typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b), "tr", { numeric: true });
      return c * sort.dir;
    });
  }, [items, sort, stockFilter, filters]);
  useEffect(() => setLimit(100), [query, stockFilter, filters, sort]);

  if (!state) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const head = (key: string, label: string, num = false) => (
    <th key={key} className={num ? "num" : undefined} aria-sort={sort.key === key ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
      <button className="sortbtn" onClick={() => setSort(sort.key === key ? { key, dir: sort.dir === 1 ? -1 : 1 } : { key, dir: 1 })}>
        {label}<span aria-hidden="true">{sort.key === key ? (sort.dir === 1 ? " ▲" : " ▼") : ""}</span>
      </button>
    </th>
  );
  const fmtVal = (v: string | number | null | undefined) => v === null || v === undefined || v === "" ? <span className="muted">—</span> : typeof v === "number" ? v.toLocaleString("tr-TR") : v;
  const money = (i: CatalogItem) => `${Number(i.price!.amount).toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 4 })} ${i.price!.currency}${i.price!.vat_status === "haric" ? " + KDV" : ""}`;
  function exportCsv() {
    const esc = (v: unknown) => { const t = v === null || v === undefined ? "" : String(v); return /[";\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
    const rows = [["Kod", ...specCols.map((c) => c.label), "Stok", "Birim fiyat", "Para birimi", "Güncelleme"],
      ...shown.map((i) => [i.code, ...specCols.map((c) => i.values[c.name]), i.stock, i.price?.amount, i.price?.currency, i.updated])];
    const blob = new Blob(["\ufeff" + rows.map((r) => r.map(esc).join(";")).join("\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "katalog-liste.csv"; a.click(); URL.revokeObjectURL(a.href);
  }
  const active = state.versions.find((v) => v.active);
  return (
    <>
      <PageHead title="Katalog" lead="Asistanın fiyat ve stok bilgisini aldığı tek kaynak. Burada olmayan bir şeyi müşteriye söylemez." />

      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      {state.maintenance ? (
        <Notice kind="warn" title="Güncelleniyor kipi açık">Cevaplar şu an stok ve fiyat söylemiyor; &quot;güncel bilgiyi uzmanlarımız iletecek&quot; diyor. Güncellemeyi bitirince kipi kapatın.</Notice>
      ) : state.stale ? (
        <Notice kind="warn" title="Katalog güncel değil">
          {state.updated_at ? `Son güncelleme ${state.updated_at}. ` : ""}Cevaplar fiyat ve stok yazmıyor. Veriler hâlâ doğruysa &quot;Fiyatların doğru olduğunu onayla&quot; deyin, değilse yeni CSV yükleyin.
        </Notice>
      ) : null}

      <section className="cards" aria-label="Durum">
        <Stat label="Katalogdaki ürün" value={active?.item_count ?? items.length} hint={`Etkin sürüm: v${state.active_id}`} />
        <Stat label="Son güncelleme" value={<span style={{ fontSize: 20 }}>{state.updated_at ?? "-"}</span>} hint="yüklenen dosyadaki en yeni tarih" />
        <Stat label="Son onay" value={<span style={{ fontSize: 20 }}>{state.checked_on ?? "-"}</span>} hint={`${state.max_age_days} günden eski bilgi güncel sayılmaz`} />
      </section>

      <div className="actions" style={{ marginTop: 0, marginBottom: 32 }}>
        <Link href="/katalog/ekle" className="btn primary">Ürün ekle</Link>
        <Link href="/katalog/yukle" className="btn">Yeni CSV yükle</Link>
        <button disabled={busy} onClick={() => run(() => send("POST", "/api/catalog/checked", {}), "Fiyatların doğru olduğu onaylandı.")}>Fiyatların doğru olduğunu onayla</button>
        <button disabled={busy} aria-pressed={state.maintenance}
                onClick={() => run(() => send("PUT", "/api/catalog/maintenance", { on: !state.maintenance }), state.maintenance ? "Güncelleniyor kipi kapatıldı." : "Güncelleniyor kipi açıldı.")}>
          {state.maintenance ? "Güncelleniyor kipini kapat" : "Güncelleniyor kipini aç"}
        </button>
      </div>
      <p className="help" style={{ marginTop: -16 }}>
        <strong>Onayla:</strong> dosyayı değiştirmeden &quot;bu fiyatlar bugün de geçerli&quot; demenizi sağlar. <strong>Güncelleniyor kipi:</strong> fiyatları elden geçirirken asistanın yanlış fiyat söylemesini engeller.
      </p>

      <h2>Ürünler</h2>
      <div className="catfilters">
        <div className="field">
          <label htmlFor="q">Ara</label>
          <input id="q" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Ürün kodu veya özellik yazın" />
        </div>
        {state.has_stock && (
          <div className="field">
            <label htmlFor="f-stock">Stok durumu</label>
            <select id="f-stock" value={stockFilter} onChange={(e) => setStockFilter(e.target.value)}>
              <option value="">Hepsi</option><option value="var">Stokta var</option><option value="yok">Tükendi</option><option value="bilinmiyor">Stok bilinmiyor</option>
            </select>
          </div>
        )}
        {specCols.filter((c) => choices[c.name]).map((c) => (
          <div className="field" key={c.name}>
            <label htmlFor={`f-${c.name}`}>{c.label}</label>
            <select id={`f-${c.name}`} value={filters[c.name] ?? ""} onChange={(e) => setFilters({ ...filters, [c.name]: e.target.value })}>
              <option value="">Hepsi</option>
              {choices[c.name].map((v) => <option key={v} value={v}>{v}</option>)}
            </select>
          </div>
        ))}
      </div>
      <div className="cattools" role="status" aria-live="polite">
        <span>{shown.length === items.length ? `${items.length} ürün` : `${items.length} üründen ${shown.length} tanesi gösteriliyor`}</span>
        {(stockFilter || Object.values(filters).some(Boolean)) && <button className="small" onClick={() => { setStockFilter(""); setFilters({}); }}>Süzgeçleri temizle</button>}
        <button className="small" disabled={shown.length === 0} onClick={exportCsv}>Listeyi CSV olarak indir</button>
      </div>
      {shown.length === 0 ? <Empty title="Kayıt bulunamadı">{items.length ? "Süzgeçlere uyan ürün yok; süzgeçleri temizleyin." : query ? "Aramayı değiştirin." : "Katalog boş; CSV yükleyin."}</Empty> : (
        <>
          <Table>
            <thead>
              <tr>
                {head("code", "Kod")}
                {specCols.map((c) => head(c.name, c.label, c.kind === "number"))}
                {state.has_stock && head("stock", "Stok", true)}
                {state.has_price && head("price", "Birim fiyat", true)}
                {head("updated", "Güncelleme")}
                <th></th>
              </tr>
            </thead>
            <tbody>
              {shown.slice(0, limit).map((i) => (
                <tr key={i.code}>
                  <td><strong>{i.code}</strong></td>
                  {specCols.map((c) => <td key={c.name} className={c.kind === "number" ? "num" : undefined}>{fmtVal(i.values[c.name])}</td>)}
                  {state.has_stock && <td className="num">{i.stock === null ? <span className="muted">—</span> : i.stock === 0 ? <span className="badge danger">tükendi</span> : i.stock.toLocaleString("tr-TR")}</td>}
                  {state.has_price && <td className="num">{i.price ? money(i) : <span className="muted">—</span>}</td>}
                  <td>{i.updated ?? <span className="muted">—</span>}</td>
                  <td className="num"><Link href={`/katalog/duzenle?kod=${encodeURIComponent(i.code)}`} className="btn small">Düzenle</Link></td>
                </tr>
              ))}
            </tbody>
          </Table>
          {shown.length > limit && <p className="cattools"><button onClick={() => setLimit(limit + 100)}>Daha fazla göster ({shown.length - limit} ürün daha)</button></p>}
        </>
      )}

      <h2>Sürüm geçmişi</h2>
      <p className="help" style={{ marginTop: -4 }}>Her yükleme ve düzenleme yeni bir sürüm oluşturur. Bir hata yaptıysanız eski sürüme tek tıkla dönebilirsiniz.</p>
      <Table>
        <thead><tr><th>Sürüm</th><th>Ne zaman</th><th>Kim</th><th>Not</th><th className="num">Ürün</th><th></th></tr></thead>
        <tbody>
          {state.versions.map((v) => (
            <tr key={v.id}>
              <td>v{v.id} {v.active && <span className="badge ok">etkin</span>}</td>
              <td>{new Date(v.created_at * 1000).toLocaleString("tr-TR")}</td><td>{v.actor}</td><td>{v.note}</td>
              <td className="num">{v.item_count}{v.error_count > 0 ? ` (${v.error_count} satır atlandı)` : ""}</td>
              <td className="num">{!v.active && <button className="small" disabled={busy} onClick={() => confirm(`v${v.id} etkinleştirilsin mi?`) && run(() => send("POST", "/api/catalog/rollback", { version_id: v.id }), `v${v.id} etkinleştirildi.`)}>Bu sürüme dön</button>}</td>
            </tr>
          ))}
        </tbody>
      </Table>
    </>
  );
}
