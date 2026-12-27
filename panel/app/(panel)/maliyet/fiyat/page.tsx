"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { FormEvent, Suspense, useEffect, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { api, PriceRow, send, Usage } from "@/lib/api";

function Form() {
  const params = useSearchParams();
  const router = useRouter();
  const editing = params.get("model") ?? "";
  const [row, setRow] = useState<PriceRow | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    Promise.all([api<PriceRow[]>("/api/pricing"), api<Usage>("/api/usage?days=90")]).then(([p, u]) => {
      setRow(p.find((x) => x.model === editing) ?? null); setModels(Object.keys(u.by_model)); setReady(true);
    }).catch(() => { setError("Veri alınamadı."); setReady(true); });
  }, [editing]);

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true); setError("");
    try {
      await send("PUT", `/api/pricing/${encodeURIComponent(String(f.get("model")).trim())}`, {
        input_per_mtok: String(f.get("input")), output_per_mtok: String(f.get("output")),
        cached_per_mtok: f.get("cached") ? String(f.get("cached")) : null, currency: String(f.get("currency") || "USD"),
      });
      router.push("/maliyet");
    } catch { setError("Kaydedilemedi: fiyatları sayı olarak yazın (ondalık için nokta)."); setBusy(false); }
  }

  if (!ready) return <Loading />;
  return (
    <>
      <PageHead back={{ href: "/maliyet", label: "Maliyet" }} title={editing ? `${editing} fiyatı` : "Model fiyatı ekle"}
        lead="Fiyatlar 1 milyon metin birimi (token) içindir. Girdiğiniz anda geçmiş çağrıların maliyeti de buna göre hesaplanır." />
      {error && <Notice kind="error">{error}</Notice>}
      <form className="card" onSubmit={save}>
        <div className="formgrid">
          <div className="field"><label htmlFor="m">Model adı</label>
            <input id="m" name="model" required list="models" defaultValue={editing} readOnly={Boolean(editing)} />
            <datalist id="models">{models.map((m) => <option key={m} value={m} />)}</datalist>
            <p className="help">{models.length ? "Kullandığınız modeller listeden seçilebilir." : "Servisin verdiği tam model adı."}</p></div>
          <div className="field"><label htmlFor="i">Girdi fiyatı</label><input id="i" name="input" required inputMode="decimal" defaultValue={row?.input_per_mtok ?? ""} placeholder="örn. 1.00" />
            <p className="help">Okunan metin için, 1 milyon metin birimi.</p></div>
          <div className="field"><label htmlFor="o">Çıktı fiyatı</label><input id="o" name="output" required inputMode="decimal" defaultValue={row?.output_per_mtok ?? ""} placeholder="örn. 5.00" />
            <p className="help">Yazılan cevap için, 1 milyon metin birimi.</p></div>
          <div className="field"><label htmlFor="cur">Para birimi</label><input id="cur" name="currency" defaultValue={row?.currency ?? "USD"} maxLength={5} /></div>
        </div>
        <details><summary>Gelişmiş: önbellekli girdi fiyatı</summary>
          <div className="field" style={{ marginTop: 12, maxWidth: 260 }}><label htmlFor="c">Önbellekli girdi</label><input id="c" name="cached" inputMode="decimal" defaultValue={row?.cached_per_mtok ?? ""} /></div></details>
        <div className="actions"><button className="primary" type="submit" disabled={busy}>Kaydet</button><button type="button" onClick={() => router.push("/maliyet")}>Vazgeç</button></div>
      </form>
    </>
  );
}
export default function PricePage() { return <Suspense fallback={<Loading />}><Form /></Suspense>; }
