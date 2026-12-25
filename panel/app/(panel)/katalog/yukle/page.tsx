"use client";

import Link from "next/link";
import { useState } from "react";
import { Notice, PageHead } from "@/components/ui";
import { send, upload, UploadReport } from "@/lib/api";

export default function CatalogUpload() {
  const [report, setReport] = useState<UploadReport | null>(null);
  const [accept, setAccept] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function onFile(file: File | undefined) {
    if (!file) return;
    setReport(null); setAccept(false); setError(""); setDone(false); setBusy(true);
    try { setReport(await upload<UploadReport>("/api/catalog/upload", file)); }
    catch (e) { setError(e instanceof Error ? e.message : "Dosya yüklenemedi."); }
    setBusy(false);
  }
  async function apply() {
    if (!report) return;
    setBusy(true); setError("");
    try { await send("POST", "/api/catalog/apply", { fingerprint: report.fingerprint, accept_errors: accept }); setDone(true); setReport(null); }
    catch (e) { setError(e instanceof Error ? e.message : "Uygulanamadı."); }
    setBusy(false);
  }

  return (
    <>
      <PageHead back={{ href: "/katalog", label: "Katalog" }} title="Yeni katalog yükle"
        lead="CSV dosyanızı seçin. Önce kontrol edilir ve neyin değişeceği gösterilir; siz onaylamadan hiçbir şey değişmez." />
      {error && <Notice kind="error">{error}</Notice>}
      {done && <Notice kind="ok" title="Yeni katalog uygulandı">Önceki sürüm saklandı, gerekirse geri dönebilirsiniz. <Link href="/katalog">Kataloğa dön →</Link></Notice>}

      <div className="card">
        <div className="field" style={{ marginBottom: 0 }}>
          <label htmlFor="csv">1. CSV dosyasını seçin</label>
          <input id="csv" type="file" accept=".csv,text/csv" disabled={busy} onChange={(e) => onFile(e.target.files?.[0])} />
          <p className="help">En fazla 5 MB. Excel&apos;den &quot;CSV olarak kaydet&quot; ile alabilirsiniz. İlk satır sütun başlıklarıdır; sütun adları büyük/küçük harf, Türkçe harf ve boşluk farkına bakılmaksızın eşleşir (&quot;Birim Fiyat&quot; = birim_fiyat). Başlangıç için <a href="/api/catalog/template.csv">boş şablonu indirin</a>.</p>
        </div>
      </div>

      {report && (
        <>
          <h2>2. Kontrol sonucu</h2>
          <section className="cards">
            <div className="card"><div className="label">Okunan ürün</div><div className="value">{report.item_count}</div></div>
            <div className="card"><div className="label">Yeni eklenecek</div><div className="value">{report.diff.added}</div></div>
            <div className="card"><div className="label">Çıkarılacak</div><div className="value" style={report.diff.removed ? { color: "var(--warn)" } : undefined}>{report.diff.removed}</div></div>
            <div className="card"><div className="label">Fiyatı değişen</div><div className="value">{report.diff.price_changed}</div></div>
            <div className="card"><div className="label">Stoku değişen</div><div className="value">{report.diff.stock_changed}</div></div>
          </section>
          {report.diff.removed > 0 && <Notice kind="warn" title="Bazı ürünler çıkarılacak">{report.diff.removed_sample.join(", ")}{report.diff.removed > report.diff.removed_sample.length ? " …" : ""} Yanlışlıkla eksik bir dosya yüklemediğinizden emin olun.</Notice>}
          {report.warnings.length > 0 && <details className="card tight"><summary>{report.warnings.length} uyarı (isteğe bağlı bak)</summary><ul>{report.warnings.map((w) => <li key={w}>{w}</li>)}</ul></details>}
          {report.error_count > 0 && (
            <Notice kind="error" title={`${report.error_count} satır hatalı; uygularsanız bu satırlar atlanır`}>
              <ul style={{ margin: "8px 0 0", paddingLeft: 20 }}>{report.errors.map((x) => <li key={x}>{x}</li>)}</ul>
              <label className="check" style={{ marginTop: 12 }}><input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} /><span>Hatalı satırların atlanmasını kabul ediyorum</span></label>
            </Notice>
          )}
          <h2>3. Onaylayın</h2>
          <div className="actions" style={{ marginTop: 0 }}>
            <button className="primary" disabled={busy || (report.error_count > 0 && !accept)} onClick={apply}>Kataloğu güncelle</button>
            <Link href="/katalog" className="btn">Vazgeç</Link>
          </div>
        </>
      )}
    </>
  );
}
