"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { AuthHero } from "@/components/AuthHero";
import { Brand } from "@/components/Brand";
import { api, Me, send, Unauthorized } from "@/lib/api";

// Panel düzeninin dışında durur: geçici parolayla girilmiş kullanıcı başka ekrana erişemez, yalnız burayı kullanır.
export default function PasswordPage() {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [show, setShow] = useState(false);

  useEffect(() => {
    api<Me>("/api/me").then(setMe).catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; });
  }, []);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    if (f.get("new") !== f.get("again")) { setError("Yeni parolalar aynı değil."); return; }
    setBusy(true); setError("");
    try {
      await send("PUT", "/api/me/password", { current: f.get("current"), new: f.get("new") });
      setDone(true);
      if (me?.must_change) window.location.href = "/";
    } catch {
      setError("Parola değiştirilemedi. Mevcut parolayı kontrol edin; yeni parola en az 12 karakter olmalı ve eskisinden farklı olmalı.");
    }
    setBusy(false);
  }

  if (!me) return null;
  const type = show ? "text" : "password";
  return (
    <main className="login">
      <AuthHero />
      <section className="login-card" aria-label="Parola">
      <form onSubmit={submit}>
        <div className="login-mobile-brand"><Brand href="/" /></div>
        {!me.must_change && (
          <Link href="/" className="crumb">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>
            Panele dön
          </Link>
        )}
        <h1>{me.must_change ? "Yeni parola belirleyin" : "Parolamı değiştir"}</h1>
        <p className="login-lead">{me.must_change ? "Geçici parolayla girdiniz. Devam etmek için kendi parolanızı belirleyin." : "Güvenliğiniz için parolayı düzenli aralıklarla yenileyin."}</p>
        <div className="field">
          <label htmlFor="current">{me.must_change ? "Geçici parola" : "Mevcut parola"}</label>
          <input id="current" name="current" type={type} autoComplete="current-password" required autoFocus />
        </div>
        <div className="field">
          <label htmlFor="new">Yeni parola</label>
          <input id="new" name="new" type={type} autoComplete="new-password" minLength={12} required aria-describedby="new-help" />
          <p id="new-help" className="help">En az 12 karakter; eskisinden farklı olmalı.</p>
        </div>
        <div className="field">
          <label htmlFor="again">Yeni parola (tekrar)</label>
          <input id="again" name="again" type={type} autoComplete="new-password" minLength={12} required />
        </div>
        <label className="check solo-show"><input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} /> Parolaları göster</label>
        <div aria-live="polite">
          {error && <div className="notice error" role="alert">{error}</div>}
          {done && <div className="notice ok" role="status">Parola değiştirildi. Diğer oturumlarınız kapatıldı.</div>}
        </div>
        <button className="primary login-submit" type="submit" disabled={busy}>
          {busy && <span className="spinner" aria-hidden="true" />}
          {busy ? "Kaydediliyor…" : "Kaydet"}
        </button>
      </form>
      </section>
    </main>
  );
}
