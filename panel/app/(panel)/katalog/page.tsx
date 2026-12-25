"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, Stat, Table } from "@/components/ui";
import { api, CatalogItem, CatalogState, send, Unauthorized } from "@/lib/api";

export default function CatalogPage() {
  const [state, setState] = useState<CatalogState | null>(null);
  const [items, setItems] = useState<CatalogItem[]>([]);
  const [query, setQuery] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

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

  if (!state) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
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
      <div className="field" style={{ maxWidth: 380 }}>
        <label htmlFor="q">Ara</label>
        <input id="q" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Ürün kodu veya özellik yazın" />
      </div>
      {items.length === 0 ? <Empty title="Kayıt bulunamadı">{query ? "Aramayı değiştirin." : "Katalog boş; CSV yükleyin."}</Empty> : (
        <Table>
          <thead><tr><th>Kod</th><th>Özellikler</th><th className="num">Stok</th><th className="num">Birim fiyat</th><th>Güncelleme</th><th></th></tr></thead>
          <tbody>
            {items.map((i) => (
              <tr key={i.code}>
                <td><strong>{i.code}</strong></td>
                <td>{Object.values(i.values).filter((v) => v !== null).join(" · ")}</td>
                <td className="num">{i.stock === null ? "-" : i.stock === 0 ? <span className="badge danger">tükendi</span> : i.stock}</td>
                <td className="num">{i.price ? `${i.price.amount} ${i.price.currency}${i.price.vat_status === "haric" ? " + KDV" : ""}` : "-"}</td>
                <td>{i.updated ?? "-"}</td>
                <td className="num"><Link href={`/katalog/duzenle?kod=${encodeURIComponent(i.code)}`} className="btn small">Düzenle</Link></td>
              </tr>
            ))}
          </tbody>
        </Table>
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
