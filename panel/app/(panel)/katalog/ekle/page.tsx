"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { api, ApiError, CatalogColumn, CatalogItem, CatalogState, send, Unauthorized } from "@/lib/api";

const VAT_LABEL: Record<string, string> = { dahil: "KDV dahil", haric: "KDV hariç" };
const NUMERIC = new Set(["number", "stock", "price", "vat_rate"]);

export default function AddItem() {
  const [state, setState] = useState<CatalogState | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [added, setAdded] = useState<{ item: CatalogItem; warnings: string[] } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<CatalogState>("/api/catalog").then((s) => {
      setState(s);
      // Para birimi ve KDV için sık kullanılan değerler hazır gelir; değiştirilebilir.
      setValues(Object.fromEntries(s.columns.filter((c) => c.kind === "currency" || c.kind === "vat_status").map((c) => [c.name, (c.options ?? [])[0] ?? ""])));
    }).catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Katalog alınamadı (bu sunucuda katalog yönetimi kapalı olabilir)."); });
  }, []);

  const set = (name: string, v: string) => setValues((cur) => ({ ...cur, [name]: v }));

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!state) return;
    setBusy(true); setError("");
    try {
      const r = await send<{ item: CatalogItem; warnings: string[] }>("POST", "/api/catalog/items", { values });
      setAdded(r);
      setValues(Object.fromEntries(state.columns.filter((c) => c.kind === "currency" || c.kind === "vat_status").map((c) => [c.name, values[c.name] ?? ""])));
    } catch (err) {
      setError(err instanceof ApiError && err.detail ? err.detail : "Kaydedilemedi. Değerleri kontrol edin.");
    }
    setBusy(false);
  }

  if (!state) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const field = (c: CatalogColumn) => {
    const id = `f-${c.name}`;
    const label = c.required ? `${c.label} *` : c.label;
    if (c.kind === "currency" || c.kind === "vat_status") {
      return (
        <div className="field" key={c.name}>
          <label htmlFor={id}>{label}</label>
          <select id={id} value={values[c.name] ?? ""} onChange={(e) => set(c.name, e.target.value)}>
            {(c.options ?? []).map((o) => <option key={o} value={o}>{c.kind === "vat_status" ? VAT_LABEL[o] ?? o : o}</option>)}
          </select>
        </div>
      );
    }
    const list = c.options && c.options.length > 0 ? `${id}-list` : undefined;
    return (
      <div className="field" key={c.name}>
        <label htmlFor={id}>{label}</label>
        <input id={id} value={values[c.name] ?? ""} onChange={(e) => set(c.name, e.target.value)} list={list} autoComplete="off"
               inputMode={NUMERIC.has(c.kind) ? "decimal" : undefined} maxLength={200} required={c.required}
               placeholder={c.kind === "code" ? "stok kodunuz (benzersiz)" : c.kind === "price" ? "örn. 1450 veya 1450,50" : undefined} />
        {list && <datalist id={list}>{(c.options ?? []).map((o) => <option key={o} value={o} />)}</datalist>}
        {c.help && <p className="help">{c.help}</p>}
        {c.kind === "price" && <p className="help">Fiyat yazarsanız para birimi ve KDV durumu da geçerli olmalı. Boş bırakırsanız cevaplarda fiyat yazılmaz.</p>}
      </div>
    );
  };

  return (
    <>
      <PageHead back={{ href: "/katalog", label: "Katalog" }} title="Ürün ekle"
        lead={`${state.profile_name} kataloğuna tek bir ürün ekleyin. Çok ürününüz varsa CSV yüklemek daha hızlıdır.`} />
      {error && <Notice kind="error">{error}</Notice>}
      {added && (
        <Notice kind="ok" title={`${added.item.code} eklendi`}>
          Yeni katalog sürümü oluştu; gerekirse geri dönebilirsiniz. Başka ürün ekleyebilir ya da <Link href="/katalog">kataloğa dönebilirsiniz →</Link>
          {added.warnings.length > 0 && <ul style={{ margin: "8px 0 0", paddingLeft: 20 }}>{added.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
        </Notice>
      )}
      <form className="card" onSubmit={save} style={{ maxWidth: 640 }}>
        {state.columns.map(field)}
        <div className="actions" style={{ marginTop: 0 }}>
          <button className="primary" type="submit" disabled={busy}>Ürünü ekle</button>
          <Link href="/katalog" className="btn">Vazgeç</Link>
        </div>
      </form>
    </>
  );
}
