"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { BulkEdit } from "@/components/CatalogBulk";
import { Empty, Loading, Notice, PageHead, SidePanel, Stat, Table } from "@/components/ui";
import { api, cap, CatalogColumn, CatalogItem, CatalogState, send, Unauthorized } from "@/lib/api";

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
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [bulk, setBulk] = useState<"price" | "stock" | null>(null);
  const [detail, setDetail] = useState<string | null>(null);
  const [thresholdText, setThresholdText] = useState("");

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
  const low = state?.low_stock_threshold ?? 0;
  const isLow = useCallback((i: CatalogItem) => low > 0 && i.stock !== null && i.stock > 0 && i.stock <= low, [low]);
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
      if (stockFilter === "az" && !isLow(i)) return false;
      if (stockFilter === "bilinmiyor" && i.stock !== null) return false;
      return Object.entries(filters).every(([k, f]) => !f || String(i.values[k] ?? "") === f);
    });
    return rows.sort((x, y) => {
      const a = val(x), b = val(y);
      const c = typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b), "tr", { numeric: true });
      return c * sort.dir;
    });
  }, [items, sort, stockFilter, filters, isLow]);
  useEffect(() => setLimit(100), [query, stockFilter, filters, sort]);

  if (!state) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const head = (key: string, label: string, num = false, extra = "") => (
    <th key={key} className={[num ? "num" : "", extra].filter(Boolean).join(" ") || undefined} aria-sort={sort.key === key ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
      <button className="sortbtn" onClick={() => setSort(sort.key === key ? { key, dir: sort.dir === 1 ? -1 : 1 } : { key, dir: 1 })}>
        {label}<span aria-hidden="true">{sort.key === key ? (sort.dir === 1 ? " ▲" : " ▼") : ""}</span>
      </button>
    </th>
  );
  const fmtVal = (v: string | number | null | undefined) => v === null || v === undefined || v === "" ? <span className="muted">—</span> : typeof v === "number" ? v.toLocaleString("tr-TR") : cap(v);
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
        {state.has_stock && <Stat label="Az kalan" value={low > 0 ? items.filter(isLow).length : "—"} hint={low > 0 ? `stoğu ${low} ve altında` : "eşik tanımlı değil"} />}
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
              <option value="">Hepsi</option><option value="var">Stokta var</option><option value="yok">Tükendi</option>{low > 0 && <option value="az">Az kalan (≤ {low})</option>}<option value="bilinmiyor">Stok bilinmiyor</option>
            </select>
          </div>
        )}
        {specCols.filter((c) => choices[c.name]).map((c) => (
          <div className="field" key={c.name}>
            <label htmlFor={`f-${c.name}`}>{c.label}</label>
            <select id={`f-${c.name}`} value={filters[c.name] ?? ""} onChange={(e) => setFilters({ ...filters, [c.name]: e.target.value })}>
              <option value="">Hepsi</option>
              {choices[c.name].map((v) => <option key={v} value={v}>{cap(v)}</option>)}
            </select>
          </div>
        ))}
      </div>
      <div className="cattools" role="status" aria-live="polite">
        <span>{shown.length === items.length ? `${items.length} ürün` : `${items.length} üründen ${shown.length} tanesi gösteriliyor`}</span>
        {(stockFilter || Object.values(filters).some(Boolean)) && <button className="small" onClick={() => { setStockFilter(""); setFilters({}); }}>Süzgeçleri temizle</button>}
        <button className="small" disabled={shown.length === 0} onClick={exportCsv}>Listeyi CSV olarak indir</button>
      </div>
      {picked.size > 0 && (
        <div className="bulkbar" role="region" aria-label="Seçili ürünler">
          <strong>{picked.size} ürün seçili</strong>
          {state.has_price && <button onClick={() => setBulk("price")}>Fiyatı değiştir</button>}
          {state.has_stock && <button onClick={() => setBulk("stock")}>Stoğu değiştir</button>}
          <button onClick={() => setPicked(new Set())}>Seçimi temizle</button>
        </div>
      )}
      {shown.length === 0 ? <Empty title="Kayıt bulunamadı">{items.length ? "Süzgeçlere uyan ürün yok; süzgeçleri temizleyin." : query ? "Aramayı değiştirin." : "Katalog boş; CSV yükleyin."}</Empty> : (
        <>
          <Table className="cattable">
            <thead>
              <tr>
                <th className="check-col"><input type="checkbox" aria-label="Görünen ürünlerin hepsini seç" checked={shown.length > 0 && shown.every((i) => picked.has(i.code))}
                  onChange={(e) => setPicked(e.target.checked ? new Set([...picked, ...shown.map((i) => i.code)]) : new Set([...picked].filter((c) => !shown.some((i) => i.code === c))))} /></th>
                {head("code", "Kod")}
                {specCols.map((c) => head(c.name, c.label, c.kind === "number"))}
                {state.has_stock && head("stock", "Stok", true)}
                {state.has_price && head("price", "Birim fiyat", true)}
                {head("updated", "Güncelleme", false, "col-date")}
                <th className="col-edit"></th>
              </tr>
            </thead>
            <tbody>
              {shown.slice(0, limit).map((i) => (
                <tr key={i.code} className={picked.has(i.code) ? "picked" : undefined}>
                  <td className="check-col"><input type="checkbox" aria-label={`${i.code} seç`} checked={picked.has(i.code)}
                    onChange={(e) => { const n = new Set(picked); if (e.target.checked) n.add(i.code); else n.delete(i.code); setPicked(n); }} /></td>
                  <td><button className="linkbtn" onClick={() => setDetail(i.code)} aria-label={`${i.code} ayrıntısını aç`}><strong>{i.code}</strong></button></td>
                  {specCols.map((c) => <td key={c.name} className={c.kind === "number" ? "num" : undefined}>{fmtVal(i.values[c.name])}</td>)}
                  {state.has_stock && <td className="num">{i.stock === null ? <span className="muted">—</span> : i.stock === 0 ? <span className="stockbox danger">Tükendi</span> : isLow(i) ? <span className="stockbox warn"><strong>{i.stock.toLocaleString("tr-TR")}</strong><small>az kaldı</small></span> : i.stock.toLocaleString("tr-TR")}</td>}
                  {state.has_price && <td className="num">{i.price ? money(i) : <span className="muted">—</span>}</td>}
                  <td className="col-date">{i.updated ?? <span className="muted">—</span>}</td>
                  <td className="num col-edit"><Link href={`/katalog/duzenle?kod=${encodeURIComponent(i.code)}`} className="btn small">Düzenle</Link></td>
                </tr>
              ))}
            </tbody>
          </Table>
          {shown.length > limit && <p className="cattools"><button onClick={() => setLimit(limit + 100)}>Daha fazla göster ({shown.length - limit} ürün daha)</button></p>}
        </>
      )}

      {state.has_stock && (
        <form className="lowform" onSubmit={(e) => { e.preventDefault(); const n = Number(thresholdText || state.low_stock_threshold); if (!Number.isInteger(n) || n < 0) { setError("Eşik 0 ya da pozitif bir tam sayı olmalı."); return; }
          void run(() => send("PUT", "/api/catalog/low-stock", { threshold: n }), n === 0 ? "Az stok uyarısı kapatıldı." : `Stoğu ${n} ve altında olan ürünler "az kaldı" olarak işaretlenecek.`); }}>
          <div className="field">
            <label htmlFor="low">Az stok uyarı eşiği (adet)</label>
            <input id="low" inputMode="numeric" value={thresholdText} onChange={(e) => setThresholdText(e.target.value)} placeholder={String(state.low_stock_threshold)} />
            <p className="help">Stoğu bu sayıya eşit ya da altında olan ürünler listede &quot;az kaldı&quot; diye işaretlenir. 0 yazarsanız uyarı kapanır. Yalnız panelde görünür; asistanın cevabını değiştirmez.</p>
          </div>
          <button type="submit" disabled={busy}>Kaydet</button>
        </form>
      )}

      {bulk && <BulkEdit kind={bulk} items={items.filter((i) => picked.has(i.code))} onClose={() => setBulk(null)}
        onDone={(msg) => { setBulk(null); setPicked(new Set()); setMessage(msg); window.scrollTo({ top: 0, behavior: "smooth" }); void load(); }} />}
      {detail && (() => {
        const it = items.find((i) => i.code === detail);
        return it ? <Detail item={it} cols={specCols} low={isLow(it)} hasStock={state.has_stock} hasPrice={state.has_price} onClose={() => setDetail(null)}
          onSaved={(msg) => { setMessage(msg); void load(); }} /> : null;
      })()}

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

function Detail({ item, cols, low, hasStock, hasPrice, onClose, onSaved }: {
  item: CatalogItem; cols: CatalogColumn[]; low: boolean; hasStock: boolean; hasPrice: boolean; onClose: () => void; onSaved: (msg: string) => void;
}) {
  const [stock, setStock] = useState("");
  const [price, setPrice] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  async function save() {
    const body: Record<string, string> = {};
    if (stock.trim()) body.stock = stock.trim();
    if (price.trim()) body.price = price.trim();
    if (!Object.keys(body).length) { setErr("Değiştirmek için stok veya fiyat yazın."); return; }
    setBusy(true); setErr("");
    try { await send("PUT", `/api/catalog/items/${encodeURIComponent(item.code)}`, body); onSaved(`${item.code} güncellendi. Yeni katalog sürümü oluştu.`); setStock(""); setPrice(""); }
    catch { setErr("Kaydedilemedi. Fiyat ve stok sayı olmalı."); }
    setBusy(false);
  }
  const dash = <span className="muted">—</span>;
  return (
    <SidePanel title={item.code} subtitle="Ürün ayrıntısı" onClose={onClose}>
      <table style={{ border: 0 }}><tbody>
        {cols.map((c) => <tr key={c.name}><td className="muted" style={{ padding: "6px 16px 6px 0" }}>{c.label}</td><td style={{ padding: "6px 0" }}>{item.values[c.name] === null || item.values[c.name] === undefined ? dash : cap(item.values[c.name])}</td></tr>)}
        {hasStock && <tr><td className="muted" style={{ padding: "6px 16px 6px 0" }}>Stok</td><td style={{ padding: "6px 0" }}>
          {item.stock === null ? dash : item.stock === 0 ? <span className="stockbox danger">Tükendi</span> : low ? <span className="stockbox warn"><strong>{item.stock.toLocaleString("tr-TR")}</strong><small>az kaldı</small></span> : item.stock.toLocaleString("tr-TR")}</td></tr>}
        {hasPrice && <tr><td className="muted" style={{ padding: "6px 16px 6px 0" }}>Birim fiyat</td><td style={{ padding: "6px 0" }}>
          {item.price ? `${Number(item.price.amount).toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 4 })} ${item.price.currency}${item.price.vat_status === "haric" ? " + KDV" : ""}` : dash}</td></tr>}
        <tr><td className="muted" style={{ padding: "6px 16px 6px 0" }}>Son güncelleme</td><td style={{ padding: "6px 0" }}>{item.updated ?? dash}</td></tr>
      </tbody></table>
      <h3>Hızlı düzenle</h3>
      {err && <Notice kind="error">{err}</Notice>}
      {hasStock && <div className="field"><label htmlFor="d-stock">Yeni stok adedi</label><input id="d-stock" inputMode="numeric" value={stock} onChange={(e) => setStock(e.target.value)} placeholder={`şu an ${item.stock ?? "—"}`} /></div>}
      {hasPrice && <div className="field"><label htmlFor="d-price">Yeni birim fiyat</label><input id="d-price" inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} placeholder={`şu an ${item.price?.amount ?? "—"}`} /></div>}
      <div className="actions"><button className="primary" disabled={busy} onClick={save}>{busy ? "Kaydediliyor…" : "Kaydet"}</button></div>
      <p className="help">Boş bıraktığınız alan değişmez. Diğer özellikleri değiştirmek için CSV dosyasını güncelleyip yeniden yükleyin.</p>
    </SidePanel>
  );
}
