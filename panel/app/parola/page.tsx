"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { Brand } from "@/components/Brand";
import { api, Me, send, Unauthorized } from "@/lib/api";

// Panel düzeninin dışında durur: geçici parolayla girilmiş kullanıcı başka ekrana erişemez, yalnız burayı kullanır.
export default function PasswordPage() {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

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
  return (
    <main className="login">
      <form onSubmit={submit}>
        <Brand href="/" />
        <h1>{me.must_change ? "Yeni parola belirleyin" : "Parolamı değiştir"}</h1>
        {me.must_change && <p className="hint" style={{ margin: "4px 0 20px" }}>Geçici parolayla girdiniz. Devam etmek için kendi parolanızı belirleyin.</p>}
        <div className="field">
          <label htmlFor="current">{me.must_change ? "Geçici parola" : "Mevcut parola"}</label>
          <input id="current" name="current" type="password" autoComplete="current-password" required />
        </div>
        <div className="field">
          <label htmlFor="new">Yeni parola (en az 12 karakter)</label>
          <input id="new" name="new" type="password" autoComplete="new-password" minLength={12} required />
        </div>
        <div className="field">
          <label htmlFor="again">Yeni parola (tekrar)</label>
          <input id="again" name="again" type="password" autoComplete="new-password" minLength={12} required />
        </div>
        {error && <div className="notice error" role="alert">{error}</div>}
        {done && <div className="notice ok" role="status">Parola değiştirildi. Diğer oturumlarınız kapatıldı.</div>}
        <button className="primary" type="submit" disabled={busy} style={{ width: "100%" }}>{busy ? "Kaydediliyor…" : "Kaydet"}</button>
        {!me.must_change && <p><Link href="/">Panele dön</Link></p>}
      </form>
    </main>
  );
}
