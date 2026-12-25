"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, CatalogItem, CatalogState, send, Unauthorized, upload, UploadReport } from "@/lib/api";

export default function CatalogPage() {
  const [state, setState] = useState<CatalogState | null>(null);
  const [items, setItems] = useState<CatalogItem[]>([]);
  const [query, setQuery] = useState("");
  const [report, setReport] = useState<UploadReport | null>(null);
  const [accept, setAccept] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [s, i] = await Promise.all([
        api<CatalogState>("/api/catalog"),
        api<CatalogItem[]>(`/api/catalog/items?q=${encodeURIComponent(query)}`),
      ]);
      setState(s);
      setItems(i);
    } catch (e) {
      if (e instanceof Unauthorized) window.location.href = "/login";
      else setError("Katalog alınamadı (bu sunucuda katalog yönetimi kapalı olabilir).");
    }
  }, [query]);

  useEffect(() => { void load(); }, [load]);

  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true); setError(""); setMessage("");
    try { await action(); setMessage(done); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "İşlem başarısız."); }
    setBusy(false);
  }

  async function onFile(file: File | undefined) {
    if (!file) return;
    setReport(null); setAccept(false); setError(""); setMessage("");
    try { setReport(await upload<UploadReport>("/api/catalog/upload", file)); }
    catch (e) { setError(e instanceof Error ? e.message : "Dosya yüklenemedi."); }
  }

  function saveItem(e: FormEvent<HTMLFormElement>, code: string) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body: Record<string, string> = {};
    if (f.get("stock")) body.stock = String(f.get("stock"));
    if (f.get("price")) body.price = String(f.get("price"));
    void run(async () => { await send("PUT", `/api/catalog/items/${encodeURIComponent(code)}`, body); setEditing(null); },
             `${code} güncellendi (yeni katalog sürümü oluştu).`);
  }

  if (!state) return error ? <p className="error" role="alert">{error}</p> : <p>Yükleniyor…</p>;

  return (
    <>
      <h1>Katalog</h1>

      {state.stale && !state.maintenance && (
        <p className="warn" role="status">
          Katalog güncel değil{state.updated_at ? ` (son güncelleme ${state.updated_at})` : ""}: cevaplar stok ve fiyat yazmıyor.
          Veri doğruysa "Fiyatlar kontrol edildi" ile onaylayın.
        </p>
      )}
      {state.maintenance && (
        <p className="warn" role="status">Güncelleniyor kipi açık: cevaplar stok ve fiyat söylemiyor, diğer cevaplar sürüyor.</p>
      )}
      {message && <p className="ok" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}

      <section className="cards" aria-label="Durum">
        <div className="card"><div className="label">Etkin sürüm</div><div className="value">v{state.active_id}</div>
          <div className="hint">son güncelleme {state.updated_at ?? "-"}</div></div>
        <div className="card"><div className="label">Kontrol edildi</div><div className="value" style={{ fontSize: 20 }}>{state.checked_on ?? "-"}</div>
          <div className="hint">{state.max_age_days} günden eski veri güncel sayılmaz</div></div>
      </section>
      <div className="actions" style={{ marginBottom: "var(--space-5)" }}>
        <button disabled={busy} onClick={() => run(() => send("POST", "/api/catalog/checked", {}), "Fiyatlar kontrol edildi olarak işaretlendi.")}>
          Fiyatlar kontrol edildi
        </button>
        <button disabled={busy} aria-pressed={state.maintenance}
                onClick={() => run(() => send("PUT", "/api/catalog/maintenance", { on: !state.maintenance }),
                                   state.maintenance ? "Güncelleniyor kipi kapatıldı." : "Güncelleniyor kipi açıldı.")}>
          {state.maintenance ? "Güncelleniyor kipini kapat" : "Güncelleniyor kipini aç"}
        </button>
      </div>

      <h2>CSV yükle</h2>
      <div className="card">
        <label htmlFor="csv">Katalog dosyası (CSV, en fazla 5 MB). Yükleme önce doğrulanır, onaylamadan uygulanmaz.</label>
        <input id="csv" type="file" accept=".csv,text/csv" onChange={(e) => onFile(e.target.files?.[0])} />
        {report && (
          <div style={{ marginTop: "var(--space-4)" }}>
            <p><strong>{report.item_count}</strong> kayıt okundu. Eklenen {report.diff.added}, çıkarılan {report.diff.removed},
              fiyatı değişen {report.diff.price_changed}, stoku değişen {report.diff.stock_changed}.</p>
            {report.diff.removed > 0 && <p className="warn">Çıkarılan kayıtlar: {report.diff.removed_sample.join(", ")}{report.diff.removed > report.diff.removed_sample.length ? " …" : ""}</p>}
            {report.warnings.length > 0 && <details><summary>{report.warnings.length} uyarı</summary><ul>{report.warnings.map((w) => <li key={w}>{w}</li>)}</ul></details>}
            {report.error_count > 0 && (
              <>
                <p className="error">{report.error_count} satır hatalı ve uygulanırsa atlanacak:</p>
                <ul>{report.errors.map((x) => <li key={x}>{x}</li>)}</ul>
                <label style={{ display: "flex", gap: 8, alignItems: "center", color: "var(--text)" }}>
                  <input type="checkbox" style={{ width: 20, minHeight: 20 }} checked={accept} onChange={(e) => setAccept(e.target.checked)} />
                  Hatalı satırların atlanmasını onaylıyorum
                </label>
              </>
            )}
            <div className="actions">
              <button className="primary" disabled={busy || (report.error_count > 0 && !accept)}
                      onClick={() => run(async () => { await send("POST", "/api/catalog/apply", { fingerprint: report.fingerprint, accept_errors: accept }); setReport(null); },
                                         "Yeni katalog uygulandı. Önceki sürüm saklandı, geri alınabilir.")}>
                Uygula
              </button>
              <button disabled={busy} onClick={() => setReport(null)}>Vazgeç</button>
            </div>
          </div>
        )}
      </div>

      <h2>Sürümler</h2>
      <table>
        <thead><tr><th>Sürüm</th><th>Zaman</th><th>Kim</th><th>Not</th><th>Kayıt</th><th></th></tr></thead>
        <tbody>
          {state.versions.map((v) => (
            <tr key={v.id}>
              <td>v{v.id} {v.active && <span className="badge">etkin</span>}</td>
              <td>{new Date(v.created_at * 1000).toLocaleString("tr-TR")}</td><td>{v.actor}</td><td>{v.note}</td>
              <td>{v.item_count}{v.error_count > 0 ? ` (${v.error_count} atlandı)` : ""}</td>
              <td>{!v.active && <button disabled={busy} onClick={() => run(() => send("POST", "/api/catalog/rollback", { version_id: v.id }), `v${v.id} etkinleştirildi.`)}>Geri al</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Kayıtlar</h2>
      <div className="field" style={{ maxWidth: 360 }}>
        <label htmlFor="q">Ara (kod veya değer)</label>
        <input id="q" value={query} onChange={(e) => setQuery(e.target.value)} />
      </div>
      {items.length === 0 ? <p className="empty">Kayıt bulunamadı.</p> : (
        <table>
          <thead><tr><th>Kod</th><th>Özellikler</th><th>Stok</th><th>Fiyat</th><th>Güncelleme</th><th></th></tr></thead>
          <tbody>
            {items.map((i) => (
              <tr key={i.code}>
                <td>{i.code}</td>
                <td>{Object.values(i.values).filter((v) => v !== null).join(" · ")}</td>
                {editing === i.code ? (
                  <td colSpan={3}>
                    <form onSubmit={(e) => saveItem(e, i.code)} className="actions" style={{ marginTop: 0 }}>
                      {state.has_stock && <input name="stock" aria-label="Yeni stok" placeholder={`stok (${i.stock ?? "-"})`} style={{ width: 140 }} />}
                      {state.has_price && <input name="price" aria-label="Yeni fiyat" placeholder={`fiyat (${i.price?.amount ?? "-"})`} style={{ width: 140 }} />}
                      <button className="primary" type="submit" disabled={busy}>Kaydet</button>
                      <button type="button" onClick={() => setEditing(null)}>Vazgeç</button>
                    </form>
                  </td>
                ) : (
                  <>
                    <td>{i.stock ?? "-"}</td>
                    <td>{i.price ? `${i.price.amount} ${i.price.currency}${i.price.vat_status === "haric" ? " + KDV" : ""}` : "-"}</td>
                    <td>{i.updated ?? "-"}</td>
                  </>
                )}
                <td>{editing !== i.code && <button disabled={busy} onClick={() => setEditing(i.code)}>Düzenle</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
