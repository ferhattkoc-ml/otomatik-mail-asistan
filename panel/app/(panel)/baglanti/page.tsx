"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Empty, Field, Loading, Notice, PageHead, Table } from "@/components/ui";
import {
  api, CatalogColumn, CatalogState, ConnectorBody, ConnectorPreview, ConnectorView, ProductMapping, SchemaResult, SchemaTable,
  send, StockDisplayView, StockMapping, Suggest, TemplateResult, Unauthorized, errorText,
} from "@/lib/api";

const SQL_PROGRAMS = ["postgres", "mysql", "mssql"];
const PROGRAM_LABEL: Record<string, string> = {
  postgres: "PostgreSQL veritabanı", mysql: "MySQL veritabanı", mssql: "SQL Server veritabanı", ornek_stok: "Örnek stok programı (deneme dosyası)",
};
const SSL_LABEL: Record<string, string> = {
  "": "Otomatik (bu bilgisayardaysa şifresiz, değilse şifreli)", require: "Şifreli bağlantı (sertifika denetlenmez)",
  "verify-ca": "Şifreli, sertifika yetkilisi denetlenir", "verify-full": "Şifreli, sertifika ve ad denetlenir", disable: "Şifresiz",
  prefer: "Mümkünse şifreli",
};
const STATUS_LABEL: Record<string, string> = { uygulandi: "Uygulandı", degisiklik_yok: "Değişiklik yok", bekliyor: "Onay bekliyor", hata: "Hata" };

type Source = { mode: "" | "c" | "v"; col: string; val: string };
const EMPTY: Source = { mode: "", col: "", val: "" };
const label = (name: string) => PROGRAM_LABEL[name] ?? name;
const when = (at: number) => new Date(at * 1000).toLocaleString("tr-TR");

export default function ConnectionPage() {
  const [view, setView] = useState<ConnectorView | null>(null);
  const [display, setDisplay] = useState<StockDisplayView | null>(null);
  const [displayLow, setDisplayLow] = useState("10");
  const [columns, setColumns] = useState<CatalogColumn[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");

  // 1. bağlantı bilgileri
  const [name, setName] = useState("");
  const [f, setF] = useState<Record<string, string>>({ host: "", port: "", veritabani: "", kullanici: "", sslmode: "", ssl_ca: "" });
  const [password, setPassword] = useState("");
  const [lines, setLines] = useState("");
  // 2. eşleme
  const [schema, setSchema] = useState<Extract<SchemaResult, { ok: true }> | null>(null);
  const [useProducts, setUseProducts] = useState(true);
  const [useStock, setUseStock] = useState(true);
  const [sellable, setSellable] = useState(false);
  const [tpl, setTpl] = useState("");
  const [tplResult, setTplResult] = useState<Extract<TemplateResult, { ok: true }> | null>(null);
  const [pTable, setPTable] = useState("");
  const [pMap, setPMap] = useState<Record<string, Source>>({});
  const [sMap, setSMap] = useState<{ table: string; code: string; quantity: string; reserved: string }>({ table: "", code: "", quantity: "", reserved: "" });
  // 3. önizleme, 4. kayıt
  const [manual, setManual] = useState(false);
  const [queries, setQueries] = useState({ urun_sorgusu: "", stok_sorgusu: "" });
  const [preview, setPreview] = useState<Extract<ConnectorPreview, { ok: true }> | null>(null);
  const [sched, setSched] = useState({ products_every: 60, stock_every: 5, stock_max_age: 15, auto_apply: false });

  const isSql = SQL_PROGRAMS.includes(name);
  const tableOf = useCallback((key: string): SchemaTable | undefined => schema?.tables.find((t) => t.key === key), [schema]);

  const load = useCallback(async () => {
    try {
      const [v, c, d] = await Promise.all([api<ConnectorView>("/api/connector"), api<CatalogState>("/api/catalog"), api<StockDisplayView>("/api/stock-display")]);
      setDisplay(d); setDisplayLow(String(d.low));
      setView(v); setColumns(c.columns.filter((x) => x.kind !== "stock"));
      const cfg = v.config;
      if (cfg) {
        setName(cfg.name);
        const o = cfg.options;
        if (SQL_PROGRAMS.includes(cfg.name)) setF((p) => ({ ...p, host: o.host ?? "", port: o.port ?? "", veritabani: o.veritabani ?? "", kullanici: o.kullanici ?? "", sslmode: o.sslmode ?? "", ssl_ca: o.ssl_ca ?? "" }));
        else setLines(Object.entries(o).map(([k, val]) => `${k}=${val}`).join("\n"));
        setQueries({ urun_sorgusu: o.urun_sorgusu ?? "", stok_sorgusu: o.stok_sorgusu ?? "" });
        setSched({ products_every: cfg.products_every, stock_every: cfg.stock_every, stock_max_age: cfg.stock_max_age, auto_apply: cfg.auto_apply });
      } else if (v.available.length) {
        setName((cur) => cur || v.available.find((a) => SQL_PROGRAMS.includes(a)) || v.available[0]);
      }
    } catch (e) {
      if (e instanceof Unauthorized) window.location.href = "/login";
      else setError("Bağlantı ayarları alınamadı (bu sunucuda katalog yönetimi kapalı olabilir).");
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  /** Programa özgü seçenekler; sorgular ayrıca eklenir. */
  function connectionOptions(): Record<string, string> {
    if (isSql) {
      const o: Record<string, string> = {};
      for (const k of ["host", "port", "veritabani", "kullanici", "sslmode", "ssl_ca"]) if (f[k].trim()) o[k] = f[k].trim();
      return o;
    }
    const o: Record<string, string> = {};
    for (const line of lines.split("\n")) {
      const i = line.indexOf("=");
      if (i > 0) o[line.slice(0, i).trim()] = line.slice(i + 1).trim();
    }
    return o;
  }
  const body = (extra: Partial<ConnectorBody> = {}, withQueries = false): ConnectorBody => ({
    name, options: { ...connectionOptions(), ...(withQueries ? Object.fromEntries(Object.entries(queries).filter(([, q]) => q.trim())) : {}) },
    ...(password ? { password } : {}), ...extra,
  });

  async function run(key: string, action: () => Promise<void>) {
    setBusy(key); setError(""); setMessage("");
    try { await action(); } catch (e) { if (e instanceof Unauthorized) window.location.href = "/login"; else setError(errorText(e, "İşlem başarısız.")); }
    setBusy("");
  }

  /** Önerilen eşlemeyi (adlardan tahmin ya da hazır şablon) formlara yazar. */
  function applySuggest(r: Extract<SchemaResult, { ok: true }>, sg: Suggest) {
    const p = sg.products, s = sg.stock;
    setUseProducts(!!p || !s); setUseStock(!!s || !p);
    setPTable(p?.table ?? r.tables[0]?.key ?? "");
    const m: Record<string, Source> = {};
    for (const c of r.columns) { const g = p?.columns[c]; m[c] = g && "column" in g ? { mode: "c", col: g.column, val: "" } : g && "value" in g ? { mode: "v", col: "", val: g.value } : EMPTY; }
    setPMap(m);
    setSMap({ table: s?.table ?? r.tables[0]?.key ?? "", code: s?.code ?? "", quantity: s?.quantity ?? "", reserved: s?.reserved ?? "" });
    setSellable(!!s?.sellable);
  }

  const fetchSchema = () => run("schema", async () => {
    const r = await send<SchemaResult>("POST", "/api/connector/schema", body());
    if (!r.ok) { setSchema(null); setError(r.message); return; }
    setSchema(r); setPreview(null); setTpl(""); setTplResult(null);
    applySuggest(r, r.suggest);
    setMessage(`${r.tables.length} tablo bulundu. Aşağıda önerilen eşlemeyi kontrol edin.`);
  });

  const applyTemplate = () => run("template", async () => {
    if (!schema || !tpl) return;
    const r = await send<TemplateResult>("POST", "/api/connector/template", { ...body(), template: tpl });
    if (!r.ok) { setTplResult(null); setError(r.message); return; }
    setPreview(null); setTplResult(r);
    const q = r.queries;
    if (q.urun_sorgusu || q.stok_sorgusu) {  // birleştirmeli şablon: hazır sorgular elle sorgu bölümüne konur, kullanıcı önizler
      setManual(true); setQueries({ urun_sorgusu: q.urun_sorgusu ?? "", stok_sorgusu: q.stok_sorgusu ?? "" });
    } else {
      setManual(false); applySuggest(schema, r.suggest);
    }
  });

  function mappings(): { products: ProductMapping | null; stock: StockMapping | null } {
    const cols: ProductMapping["columns"] = {};
    for (const [k, s] of Object.entries(pMap)) {
      if (s.mode === "c" && s.col) cols[k] = { column: s.col };
      else if (s.mode === "v" && s.val.trim()) cols[k] = { value: s.val.trim() };
    }
    return {
      products: useProducts ? { table: pTable, columns: cols } : null,
      stock: useStock ? { table: sMap.table, code: sMap.code, quantity: sMap.quantity, reserved: sellable ? null : sMap.reserved || null } : null,
    };
  }

  const runPreview = () => run("preview", async () => {
    let q = queries;
    if (!manual) {
      const m = mappings();
      if (!m.products && !m.stock) { setError("Ürün veya stoktan en az birini seçin."); return; }
      const b = await send<{ ok: boolean; message?: string; urun_sorgusu: string; stok_sorgusu: string }>("POST", "/api/connector/build", { ...body(), ...m });
      if (!b.ok) { setError(b.message ?? "Sorgu üretilemedi."); return; }
      q = { urun_sorgusu: b.urun_sorgusu, stok_sorgusu: b.stok_sorgusu }; setQueries(q);
    }
    const r = await send<ConnectorPreview>("POST", "/api/connector/test", {
      ...body(), options: { ...connectionOptions(), ...Object.fromEntries(Object.entries(q).filter(([, v]) => v.trim())) },
    });
    if (!r.ok) { setPreview(null); setError(r.message); return; }
    setPreview(r);
  });

  const save = () => run("save", async () => {
    await send("PUT", "/api/connector", body(sched, true));
    setPassword(""); setMessage("Bağlantı kaydedildi. Çalıştırıcı bir sonraki turda stok ve ürünü çekecek; durumu aşağıda görürsünüz.");
    await load();
  });
  const saveDisplay = (mode: string) => run("display", async () => {
    const low = Number(displayLow.replace(",", "."));
    if (!(low > 0)) { setError("\"Sınırlı\" eşiği 0'dan büyük bir sayı olmalı."); return; }
    const previous = display;
    setDisplay((d) => (d ? { ...d, mode } : d)); // seçim hemen görünsün; kayıt başarısız olursa geri alınır
    try {
      setDisplay(await send<StockDisplayView>("PUT", "/api/stock-display", { mode, low }));
      setMessage("Stok gösterimi kaydedildi. Çalıştırıcı bir sonraki mailde yeni ayarı kullanır.");
    } catch (e) {
      setDisplay(previous);
      throw e;
    }
  });
  const pull = (part: "stock" | "products") => run(part, async () => {
    const r = await send<{ status: string; note: string }>("POST", "/api/connector/run", { part });
    setMessage(`${part === "stock" ? "Stok" : "Ürün"}: ${STATUS_LABEL[r.status] ?? r.status}. ${r.note}`);
    await load();
  });
  const remove = () => run("delete", async () => {
    await send("DELETE", "/api/connector", {});
    setMessage("Bağlantı kaldırıldı. Stok yine katalogdaki sütundan gelir.");
    setSchema(null); setPreview(null); setQueries({ urun_sorgusu: "", stok_sorgusu: "" }); setPassword("");
    await load();
  });

  /** Stok alanı ayrı sorgudan gelir; ürün önizlemesinde boş olması sorun değildir. */
  const emptyFields = (names: string[]) => names.filter((n) => columns.some((c) => c.name === n));
  const colOptions = useMemo(() => (key: string) => tableOf(key)?.columns.map((c) => c.name) ?? [], [tableOf]);

  if (!view) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const cfg = view.config;
  const canTest = name && (isSql ? f.host && f.veritabani && f.kullanici : true);
  const hasQuery = queries.urun_sorgusu.trim() || queries.stok_sorgusu.trim();

  return (
    <>
      <PageHead title="Stok programı bağlantısı"
        lead="Ürün ve stok bilgisini firmanın kendi veritabanından otomatik alın. Asistan yalnız okur; programınıza hiçbir şey yazmaz." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}

      {display && (
        <section className="card" aria-label="Stok gösterimi">
          <h2 style={{ marginTop: 0 }}>Müşteriye stok nasıl söylensin?</h2>
          <p className="help" style={{ marginTop: -4 }}>Katalogdaki ve bağlı programdaki stok için geçerlidir. Stok bilgisi eskiyse hangi seçenek olursa olsun stok söylenmez.</p>
          <div role="radiogroup" aria-label="Stok gösterimi" style={{ display: "grid", gap: 12 }}>
            {display.modes.map((m) => (
              <label key={m.id} className="check">
                <input type="radio" name="stockdisplay" checked={display.mode === m.id} onChange={() => saveDisplay(m.id)} />
                <span>{m.label}{m.id === "bant" && <> <span className="badge accent">önerilen</span></>}</span>
              </label>
            ))}
          </div>
          {display.mode === "bant" && (
            <div style={{ maxWidth: 320, marginTop: 16 }}>
              <Field id="low" label="Kaç ve altı &quot;sınırlı sayıda&quot; sayılsın" help="Ürünün birimine göre seçin (adet, metre, m²…). Bu miktarın üstü &quot;stokta mevcut&quot; denir.">
                <input id="low" inputMode="decimal" value={displayLow} onChange={(e) => setDisplayLow(e.target.value)} onBlur={() => Number(displayLow.replace(",", ".")) !== display.low && saveDisplay(display.mode)} />
              </Field>
            </div>
          )}
          {display.mode === "bant" && <p className="help">Talep edilen miktar stoktan fazlaysa müşteriye sayı söylenmez; &quot;teyit edip döneceğiz&quot; denir ve görüşme size düşer.</p>}
        </section>
      )}

      {cfg ? (
        <section className="card" aria-label="Kayıtlı bağlantı">
          <h2 style={{ marginTop: 0 }}>Kayıtlı bağlantı: {label(cfg.name)}</h2>
          <Table>
            <thead><tr><th>Ne</th><th>Son çekim</th><th>Sonuç</th></tr></thead>
            <tbody>
              {(["products", "stock"] as const).map((k) => {
                const st = view.state[k];
                return (
                  <tr key={k}>
                    <td>{k === "stock" ? `Stok (her ${cfg.stock_every} dk)` : `Ürün (her ${cfg.products_every} dk)`}</td>
                    <td>{st ? when(st.at) : "henüz çekilmedi"}</td>
                    <td>{st ? <><span className={`badge ${st.status === "hata" ? "danger" : st.status === "bekliyor" ? "warn" : "ok"}`}>{STATUS_LABEL[st.status] ?? st.status}</span> {st.note}</> : "-"}</td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
          {view.state.load && <Notice kind="error" title="Bağlayıcı yüklenemedi">{view.state.load.note}</Notice>}
          <p className="help">Stok {cfg.stock_max_age} dakikadan eskiyse asistan stok sayısı söylemez, &quot;güncel stok bilgisini teyit edip döneceğiz&quot; der ve görüşme size düşer.</p>
          <div className="actions" style={{ marginTop: 0 }}>
            <button disabled={!!busy} onClick={() => pull("stock")}>Stoğu şimdi çek</button>
            <button disabled={!!busy} onClick={() => pull("products")}>Ürünleri şimdi çek</button>
            <button className="danger" disabled={!!busy} onClick={() => confirm("Bağlantı ve kayıtlı parola silinsin mi? Stok yine katalogdaki sütundan gelir.") && remove()}>Bağlantıyı kaldır</button>
          </div>
        </section>
      ) : (
        <Notice title="Henüz bağlantı yok">Stok bilgisi şu an katalogdaki sütundan geliyor. Aşağıdan veritabanınızı bağlayabilirsiniz.</Notice>
      )}

      {!view.secrets_ready && <Notice kind="warn" title="Parola saklanamaz">Sunucuda <code>POSTA_ANAHTAR</code> tanımlı değil; bağlantı parolası kaydedilemez. Parolasız bağlantılar çalışır.</Notice>}
      {view.available.length === 0 ? <Empty title="Hiç bağlayıcı yok">Sunucudaki <code>connectors/</code> klasörü boş.</Empty> : (
        <>
          <h2>1. Veritabanına bağlanın</h2>
          <div className="card">
            <Field id="prog" label="Program" help="Veritabanı türünü seçin. Başka bir programınız için sunucuya bağlayıcı dosyası konabilir (docs/BAGLAYICI.md).">
              <select id="prog" value={name} onChange={(e) => { setName(e.target.value); setSchema(null); setPreview(null); }}>
                {view.available.map((a) => <option key={a} value={a}>{label(a)}</option>)}
              </select>
            </Field>
            {isSql ? (
              <>
                <div className="grid2">
                  <Field id="host" label="Adres" help="Örn. 192.168.1.20 veya db.firma.local"><input id="host" value={f.host} onChange={(e) => setF({ ...f, host: e.target.value })} autoComplete="off" /></Field>
                  <Field id="port" label="Port" help={name === "mysql" ? "Boşsa 3306" : name === "mssql" ? "Boşsa 1433" : "Boşsa 5432"}><input id="port" inputMode="numeric" value={f.port} onChange={(e) => setF({ ...f, port: e.target.value })} /></Field>
                  <Field id="db" label="Veritabanı adı"><input id="db" value={f.veritabani} onChange={(e) => setF({ ...f, veritabani: e.target.value })} autoComplete="off" /></Field>
                  <Field id="usr" label="Kullanıcı adı" help="Yalnız okuma (SELECT) yetkisi olan bir kullanıcı açın."><input id="usr" value={f.kullanici} onChange={(e) => setF({ ...f, kullanici: e.target.value })} autoComplete="off" /></Field>
                </div>
                <Field id="pw" label="Parola" help={view.password_set ? "Kayıtlı bir parola var. Değiştirmek için yenisini yazın; boş bırakırsanız kayıtlı olan kullanılır." : "Şifrelenerek saklanır, ekranda bir daha görünmez."}>
                  <input id="pw" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" placeholder={view.password_set ? "•••••• (kayıtlı)" : ""} />
                </Field>
                <Field id="ssl" label="Bağlantı güvenliği" help="Veritabanı başka bir bilgisayardaysa şifreli bağlantı zorunludur.">
                  <select id="ssl" value={f.sslmode} onChange={(e) => setF({ ...f, sslmode: e.target.value })}>
                    {Object.keys(SSL_LABEL).filter((k) => (name !== "mysql" || k !== "prefer") && (name !== "mssql" || ["", "require", "disable"].includes(k))).map((k) => <option key={k} value={k}>{SSL_LABEL[k]}</option>)}
                  </select>
                </Field>
                {name === "mysql" && (f.sslmode === "verify-ca" || f.sslmode === "verify-full") && (
                  <Field id="ca" label="Sertifika yetkilisi dosyası" help="Sunucudaki .pem dosyasının yolu."><input id="ca" value={f.ssl_ca} onChange={(e) => setF({ ...f, ssl_ca: e.target.value })} /></Field>
                )}
              </>
            ) : (
              <Field id="opts" label="Seçenekler" help="Her satıra bir seçenek: ad=değer. Bu programın seçenekleri bağlayıcı dosyasının başında yazar.">
                <textarea id="opts" rows={4} value={lines} onChange={(e) => setLines(e.target.value)} spellCheck={false} />
              </Field>
            )}
            {isSql ? (
              <div className="actions" style={{ marginTop: 0 }}>
                <button className="primary" disabled={!!busy || !canTest} onClick={fetchSchema}>{busy === "schema" ? "Bağlanılıyor…" : "Bağlan ve tabloları getir"}</button>
              </div>
            ) : <p className="help">Bu program için tablo seçimi yok; aşağıdaki &quot;Önizle&quot; seçenekleri dener.</p>}
          </div>

          {isSql && schema && (
            <>
              <h2>2. Alanları eşleyin</h2>
              <p className="help" style={{ marginTop: -4 }}>Önerileri adlardan tahmin ettik; yanlışsa açılır listeden düzeltin. Programda olmayan alanlara (örn. para birimi) sabit bir değer yazabilirsiniz.</p>

              {schema.templates.length > 0 && (
                <div className="card">
                  <Field id="tpl" label="Hazır program şablonu" help="Programınız listedeyse tablo ve sütun adlarını şablondan alırız. Sonucu yine siz kontrol edersiniz.">
                    <select id="tpl" value={tpl} onChange={(e) => { setTpl(e.target.value); setTplResult(null); }}>
                      <option value="">Şablon kullanma (adlardan tahmin)</option>
                      {schema.templates.map((t) => <option key={t.id} value={t.id}>{t.name}{t.status === "dogrulandi" ? "" : " (doğrulanmadı)"}</option>)}
                    </select>
                  </Field>
                  {tpl && <div className="actions"><button disabled={!!busy} onClick={applyTemplate}>{busy === "template" ? "Uygulanıyor…" : "Şablonu uygula"}</button></div>}
                  {tplResult && (
                    <>
                      {tplResult.template.status === "dogrulanmadi"
                        ? <Notice kind="warn" title="Bu şablon gerçek bir veritabanıyla doğrulanmadı.">{tplResult.template.verification} Aşağıdaki eşlemeyi ve önizlemeyi dikkatle kontrol edin.</Notice>
                        : <Notice kind="ok" title="Doğrulanmış şablon.">{tplResult.template.verification}</Notice>}
                      {tplResult.template.note && <p className="help">{tplResult.template.note}</p>}
                      {(tplResult.queries.urun_sorgusu || tplResult.queries.stok_sorgusu) && <p className="help">Bu şablon birkaç tabloyu birleştiriyor. Hazır sorgular aşağıda "Sorguları elle yazmak istiyorum" bölümüne konuldu; önizleyip kontrol edin.</p>}
                      {tplResult.missing.length > 0
                        ? <Notice kind="warn" title="Şablonda olup veritabanınızda bulunamayanlar:"><ul>{tplResult.missing.map((m) => <li key={m}>{m}</li>)}</ul>Bu alanları aşağıdan elle eşleyebilirsiniz.</Notice>
                        : <p className="help">Şablondaki tüm tablo ve sütunlar veritabanınızda bulundu.</p>}
                    </>
                  )}
                </div>
              )}

              {manual ? (
                <p className="help">Elle sorgu kipindesiniz: aşağıdaki sorgular kullanılır, alan eşleme kartları gizlendi. Eşlemeyle çalışmak için "Sorguları elle yazmak istiyorum" işaretini kaldırın.</p>
              ) : (
                <>
              <div className="card">
                <label className="check"><input type="checkbox" checked={useProducts} onChange={(e) => setUseProducts(e.target.checked)} /><span><strong>Ürün bilgisini de bu programdan al</strong> (kod, özellikler, fiyat). Yeni ürünler kataloga girmeden önce size onaya düşer.</span></label>
                {useProducts && (
                  <>
                    <Field id="ptab" label="Ürün tablosu"><select id="ptab" value={pTable} onChange={(e) => { setPTable(e.target.value); setPMap(Object.fromEntries(Object.keys(pMap).map((k) => [k, EMPTY]))); }}>
                      {schema.tables.map((t) => <option key={t.key} value={t.key}>{t.key} ({t.columns.length} sütun)</option>)}
                    </select></Field>
                    <Table>
                      <thead><tr><th>Katalog alanı</th><th>Programdaki karşılığı</th></tr></thead>
                      <tbody>
                        {columns.map((c, i) => {
                          const s = pMap[c.name] ?? EMPTY;
                          const set = (n: Source) => setPMap({ ...pMap, [c.name]: n });
                          return (
                            <tr key={c.name}>
                              <td><strong>{c.label}</strong>{(c.required || i === 0) && <> <span className="badge warn">zorunlu</span></>}<br /><code>{c.name}</code></td>
                              <td>
                                <select aria-label={`${c.label} karşılığı`} value={s.mode === "c" ? `c:${s.col}` : s.mode === "v" ? "v" : ""}
                                  onChange={(e) => { const v = e.target.value; set(v === "" ? EMPTY : v === "v" ? { mode: "v", col: "", val: s.val } : { mode: "c", col: v.slice(2), val: "" }); }}>
                                  <option value="">(boş bırak)</option>
                                  {colOptions(pTable).map((n) => <option key={n} value={`c:${n}`}>Sütun: {n}</option>)}
                                  {i > 0 && <option value="v">Sabit değer yaz…</option>}
                                </select>
                                {s.mode === "v" && <input aria-label={`${c.label} sabit değeri`} style={{ marginTop: 8 }} maxLength={50} value={s.val} onChange={(e) => set({ ...s, val: e.target.value })} placeholder="örn. TL" />}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </Table>
                  </>
                )}
              </div>

              <div className="card">
                <label className="check"><input type="checkbox" checked={useStock} onChange={(e) => setUseStock(e.target.checked)} /><span><strong>Stok miktarını bu programdan al</strong> (dakikalar içinde güncellenir).</span></label>
                {useStock && (
                  <div className="grid2">
                    <Field id="stab" label="Stok tablosu"><select id="stab" value={sMap.table} onChange={(e) => setSMap({ table: e.target.value, code: "", quantity: "", reserved: "" })}>
                      {schema.tables.map((t) => <option key={t.key} value={t.key}>{t.key}</option>)}
                    </select></Field>
                    <Field id="scode" label="Ürün kodu sütunu" help="Katalogdaki koda karşılık gelmeli.">
                      <select id="scode" value={sMap.code} onChange={(e) => setSMap({ ...sMap, code: e.target.value })}><option value="">Seçin</option>{colOptions(sMap.table).map((n) => <option key={n}>{n}</option>)}</select>
                    </Field>
                    <Field id="sqty" label="Miktar sütunu" help="Aynı ürün birden çok depodaysa miktarlar toplanır.">
                      <select id="sqty" value={sMap.quantity} onChange={(e) => setSMap({ ...sMap, quantity: e.target.value })}><option value="">Seçin</option>{colOptions(sMap.table).map((n) => <option key={n}>{n}</option>)}</select>
                    </Field>
                    <Field id="sres" label="Rezerve (ayrılmış) miktar sütunu" help={sellable ? "Seçtiğiniz miktar zaten satılabilir stok olduğu için rezerve düşülmez." : "Varsa satılabilir stok = eldeki − rezerve olur."}>
                      <select id="sres" disabled={sellable} value={sellable ? "" : sMap.reserved} onChange={(e) => setSMap({ ...sMap, reserved: e.target.value })}><option value="">(yok)</option>{colOptions(sMap.table).map((n) => <option key={n}>{n}</option>)}</select>
                    </Field>
                    <label className="check" style={{ gridColumn: "1 / -1" }}><input type="checkbox" checked={sellable} onChange={(e) => setSellable(e.target.checked)} /><span><strong>Seçtiğim miktar sütunu zaten satılabilir stok</strong> (programım rezerveyi kendisi düşüyor). İşaretliyse rezerve düşülmez; işaretli değilse seçtiğiniz miktar eldeki stok sayılır.</span></label>
                  </div>
                )}
              </div>
                </>
              )}
            </>
          )}

          <h2>{isSql && schema ? "3. Önizleyin" : "2. Önizleyin"}</h2>
          <div className="card">
            <p className="help" style={{ marginTop: 0 }}>Önizleme veritabanından okur ama hiçbir şey kaydetmez; katalog ve stok değişmez.</p>
            {isSql && (
              <label className="check" style={{ marginBottom: 12 }}><input type="checkbox" checked={manual} onChange={(e) => setManual(e.target.checked)} /><span>Sorguları elle yazmak istiyorum (ileri düzey; yalnız tek bir SELECT)</span></label>
            )}
            {(manual || !isSql) && (
              <div className="grid2">
                <Field id="q1" label="Ürün sorgusu" help="Katalog sütun adlarıyla döndürmeli, örn. fiyat AS birim_fiyat."><textarea id="q1" rows={4} spellCheck={false} value={queries.urun_sorgusu} onChange={(e) => setQueries({ ...queries, urun_sorgusu: e.target.value })} /></Field>
                <Field id="q2" label="Stok sorgusu" help="Tam iki sütun: ürün kodu, satılabilir miktar."><textarea id="q2" rows={4} spellCheck={false} value={queries.stok_sorgusu} onChange={(e) => setQueries({ ...queries, stok_sorgusu: e.target.value })} /></Field>
              </div>
            )}
            <div className="actions" style={{ marginTop: 0 }}>
              <button className="primary" disabled={!!busy || !canTest || (isSql && !schema && !manual) || (!isSql && !hasQuery)} onClick={runPreview}>{busy === "preview" ? "Okunuyor…" : "Önizle"}</button>
            </div>
          </div>

          {preview && (
            <section aria-label="Önizleme sonucu">
              {preview.products && (
                <>
                  <h3 className="previewhead">Ürünler: {preview.products.total} kayıt okundu</h3>
                  {emptyFields(preview.products.empty).length > 0 && <Notice kind="warn" title="Bu katalog alanları boş geldi">{emptyFields(preview.products.empty).join(", ")}. Zorunluysa eşlemeyi düzeltin; yoksa bu bilgi cevaplarda kullanılamaz.</Notice>}
                  {preview.products.unused.length > 0 && <Notice title="Kullanılmayan sütunlar">{preview.products.unused.join(", ")} (katalogda karşılığı yok).</Notice>}
                  <div className="nowrap"><Table>
                    <thead><tr>{Object.keys(preview.products.sample[0] ?? {}).map((k) => <th key={k}>{k}</th>)}</tr></thead>
                    <tbody>{preview.products.sample.map((r, i) => <tr key={i}>{Object.values(r).map((v, j) => <td key={j}>{v}</td>)}</tr>)}</tbody>
                  </Table></div>
                  {preview.products.total > preview.products.sample.length && <p className="help">İlk {preview.products.sample.length} satır gösteriliyor.</p>}
                </>
              )}
              {preview.stock && (
                <>
                  <h3 className="previewhead">Stok: {preview.stock.total} ürün, {preview.stock.in_stock} tanesi stokta</h3>
                  <Table>
                    <thead><tr><th>Ürün kodu</th><th className="num">Satılabilir miktar</th></tr></thead>
                    <tbody>{preview.stock.sample.map((r) => <tr key={r.code}><td>{r.code}</td><td className="num">{r.quantity === 0 ? <span className="badge danger">yok</span> : r.quantity}</td></tr>)}</tbody>
                  </Table>
                </>
              )}
              {isSql && !manual && hasQuery && (
                <details className="card tight"><summary>Üretilen sorgular (ileri düzey)</summary>
                  {queries.urun_sorgusu && <pre className="mailbody">{queries.urun_sorgusu}</pre>}
                  {queries.stok_sorgusu && <pre className="mailbody">{queries.stok_sorgusu}</pre>}
                </details>
              )}

              <h2>{isSql && schema ? "4. Zamanlayın ve kaydedin" : "3. Zamanlayın ve kaydedin"}</h2>
              <div className="card">
                <div className="grid2">
                  <Field id="se" label="Stok kaç dakikada bir çekilsin" help="En az 1."><input id="se" type="number" min={1} value={sched.stock_every} onChange={(e) => setSched({ ...sched, stock_every: Number(e.target.value) })} /></Field>
                  <Field id="ma" label="Stok en çok kaç dakika eski olabilir" help="Bundan eskiyse asistan stok sayısı söylemez."><input id="ma" type="number" min={1} value={sched.stock_max_age} onChange={(e) => setSched({ ...sched, stock_max_age: Number(e.target.value) })} /></Field>
                  {preview.products && <Field id="pe" label="Ürünler kaç dakikada bir çekilsin" help="En az 15."><input id="pe" type="number" min={15} value={sched.products_every} onChange={(e) => setSched({ ...sched, products_every: Number(e.target.value) })} /></Field>}
                </div>
                {preview.products && (
                  <label className="check"><input type="checkbox" checked={sched.auto_apply} onChange={(e) => setSched({ ...sched, auto_apply: e.target.checked })} /><span>Hatasız ürün güncellemelerini onaysız uygula. Kapalıyken her değişiklik önce <strong>Katalog</strong> sayfasında size onaya düşer (önerilen).</span></label>
                )}
                <div className="actions">
                  <button className="primary" disabled={!!busy} onClick={save}>{busy === "save" ? "Kaydediliyor…" : cfg ? "Değişiklikleri kaydet" : "Bağlantıyı kaydet"}</button>
                </div>
              </div>
            </section>
          )}
        </>
      )}
    </>
  );
}
