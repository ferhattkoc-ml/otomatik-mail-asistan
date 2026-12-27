"use client";

import { FormEvent, useRef, useState } from "react";
import { Brand } from "@/components/Brand";

const POINTS = [
  { title: "Fiyat ve stok kataloğunuzdan gelir", text: "Cevaptaki her rakam kataloğunuzdan okunur; asistan tahmin yürütmez.",
    icon: <path d="M4 7h16M4 12h16M4 17h10" /> },
  { title: "Emin olmadığı maili size bırakır", text: "Belirsiz kalan ya da önemli görünen cevaplar onayınızı bekler.",
    icon: <><circle cx="12" cy="8" r="3.2" /><path d="M5.5 20c.6-3.6 3.2-5.6 6.5-5.6s5.9 2 6.5 5.6" /></> },
  { title: "Yapılan her işlem kayıtlıdır", text: "Kimin neyi ne zaman değiştirdiği etkinlik geçmişinde görünür.",
    icon: <><circle cx="12" cy="12" r="8" /><path d="M12 7.5V12l3 2" /></> },
];

export default function LoginPage() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [show, setShow] = useState(false);
  const [caps, setCaps] = useState(false);
  const userRef = useRef<HTMLInputElement>(null);
  const passRef = useRef<HTMLInputElement>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    const res = await fetch("/api/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ username: form.get("username"), password: form.get("password") }),
    }).catch(() => null);
    if (res?.ok) {
      const me = await fetch("/api/me").then((r) => r.json()).catch(() => ({ must_change: false }));
      window.location.href = me.must_change ? "/parola" : "/";
      return;
    }
    setBusy(false);
    if (!res) {
      setError("Sunucuya ulaşılamadı. Bağlantınızı kontrol edip tekrar deneyin.");
    } else if (res.status === 429) {
      const wait = Math.ceil(Number(res.headers.get("Retry-After") ?? 0) / 60);
      setError(`Çok fazla başarısız deneme. ${wait || 1} dakika sonra tekrar deneyin.`);
    } else {
      setError("Kullanıcı adı veya parola hatalı. Parolanızı unuttuysanız yöneticinize başvurun.");
      passRef.current?.select();
    }
  }

  return (
    <main className="login">
      <section className="login-hero" aria-label="Posta Asistan hakkında">
        <div className="login-hero-in">
          <div className="login-logo"><Brand href="/login" /></div>
          <h2 className="login-claim">Müşteri maillerine hızlı, doğru ve kayıtlı cevap.</h2>
          <p className="login-sub">Gelen maili anlar, kataloğunuza bakar, cevabı yazar. Siz yalnızca emin olmadıklarını onaylarsınız.</p>
          <ul className="login-points">
            {POINTS.map((p) => (
              <li key={p.title}>
                <span className="login-ico" aria-hidden="true">
                  <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{p.icon}</svg>
                </span>
                <div><strong>{p.title}</strong><span>{p.text}</span></div>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section className="login-card" aria-label="Giriş">
        <form onSubmit={submit} noValidate={false}>
          <div className="login-mobile-brand"><Brand href="/login" /></div>
          <h1>Hoş geldiniz</h1>
          <p className="login-lead">Yöneticinin size verdiği kullanıcı adı ve parola ile giriş yapın.</p>

          <div className="field">
            <label htmlFor="username">Kullanıcı adı</label>
            <input ref={userRef} id="username" name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} required autoFocus
              aria-invalid={error ? true : undefined} aria-describedby={error ? "login-error" : undefined} />
          </div>
          <div className="field">
            <label htmlFor="password">Parola</label>
            <div className="pw">
              <input ref={passRef} id="password" name="password" type={show ? "text" : "password"} autoComplete="current-password" required
                aria-invalid={error ? true : undefined} aria-describedby={error ? "login-error" : caps ? "login-caps" : undefined}
                onKeyUp={(e) => setCaps(e.getModifierState?.("CapsLock") ?? false)} onBlur={() => setCaps(false)} />
              <button type="button" className="pw-toggle" onClick={() => setShow(!show)} aria-pressed={show} aria-label={show ? "Parolayı gizle" : "Parolayı göster"}>
                {show ? "Gizle" : "Göster"}
              </button>
            </div>
            {caps && <p id="login-caps" className="help" role="status">Büyük harf kilidi (Caps Lock) açık.</p>}
          </div>

          <div id="login-error" aria-live="polite">{error && <div className="notice error" role="alert">{error}</div>}</div>

          <button className="primary login-submit" type="submit" disabled={busy}>
            {busy && <span className="spinner" aria-hidden="true" />}
            {busy ? "Giriş yapılıyor…" : "Giriş yap"}
          </button>
          <p className="login-foot">Bu panel yalnızca yetkili kullanıcılar içindir.</p>
        </form>
      </section>
    </main>
  );
}
