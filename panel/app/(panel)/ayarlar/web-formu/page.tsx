"use client";

import { useEffect, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { api, ApiError, send, Unauthorized } from "@/lib/api";

type FormSettings = { enabled: boolean; origins: string[] };

const SNIPPET = `<form id="posta-formu">
  <input name="name" placeholder="Adınız" maxlength="100">
  <input name="email" type="email" placeholder="E-posta adresiniz" required>
  <textarea name="message" placeholder="Mesajınız" required maxlength="5000"></textarea>
  <input name="website" tabindex="-1" autocomplete="off" style="position:absolute;left:-9999px" aria-hidden="true">
  <button type="submit">Gönder</button>
  <p id="posta-sonuc" role="status"></p>
</form>
<script>
document.getElementById("posta-formu").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, out = document.getElementById("posta-sonuc");
  const res = await fetch("https://API-ADRESINIZ/api/public/web-form", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: f.name.value, email: f.email.value, message: f.message.value, website: f.website.value }),
  });
  const data = await res.json().catch(() => ({}));
  out.textContent = res.ok ? "Mesajınız alındı, en kısa sürede dönüş yapılacaktır." : (data.detail || "Gönderilemedi.");
  if (res.ok) f.reset();
});
</script>`;

export default function WebFormPage() {
  const [value, setValue] = useState<FormSettings | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [origins, setOrigins] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<FormSettings>("/api/web-form-settings").then((v) => { setValue(v); setEnabled(v.enabled); setOrigins(v.origins.join("\n")); })
      .catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Web formu ayarları alınamadı."); });
  }, []);

  if (!value) return error ? <Notice kind="error">{error}</Notice> : <Loading />;

  async function save() {
    setBusy(true); setError(""); setMessage("");
    try {
      const v = await send<FormSettings>("PUT", "/api/web-form-settings", { enabled, origins: origins.split(/[\n,;]+/).map((x) => x.trim()).filter(Boolean) });
      setValue(v); setEnabled(v.enabled); setOrigins(v.origins.join("\n")); setMessage("Kaydedildi.");
    } catch (e) { setError(e instanceof ApiError && e.detail ? e.detail : "Kaydedilemedi."); }
    setBusy(false);
  }

  return (
    <>
      <PageHead title="Web formu" back={{ href: "/ayarlar", label: "Ayarlar" }}
        lead="Sitenizdeki iletişim formundan gelen mesajlar, e-posta gibi aynı hattan geçer ve cevap formda yazılan adrese mail olarak gider." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      <Notice kind="info" title="Güvenlik">
        Formda yazılan adres doğrulanamaz; bu yüzden form cevapları hiçbir zaman kendiliğinden gitmez, Giden mailler sayfasında onayınızı bekler.
        Her ziyaretçi saatte en çok 5, form toplamda saatte en çok 100 mesaj gönderebilir. Yalnız aşağıda yazdığınız sitelerden gönderim kabul edilir.
      </Notice>
      <section className="card">
        <label><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Web formunu kabul et</label>
        <label htmlFor="wf-origins">İzinli site adresleri</label>
        <textarea id="wf-origins" rows={3} value={origins} onChange={(e) => setOrigins(e.target.value)} placeholder="https://www.firmaniz.com" />
        <div className="hint">Her satıra bir adres, <code>https://</code> ile birlikte. Formu koyacağınız sayfanın bulunduğu site.</div>
        <div className="actions"><button className="primary" disabled={busy} onClick={save}>Kaydet</button></div>
      </section>
      <h2>Sitenize eklenecek form</h2>
      <p className="hint"><code>API-ADRESINIZ</code> yerine bu programın dışarıdan erişilen adresini yazın. Kodu sitenizin iletişim sayfasına yapıştırın.</p>
      <textarea readOnly rows={22} value={SNIPPET} style={{ width: "100%", fontFamily: "monospace" }} onFocus={(e) => e.currentTarget.select()} aria-label="Form kodu" />
    </>
  );
}
