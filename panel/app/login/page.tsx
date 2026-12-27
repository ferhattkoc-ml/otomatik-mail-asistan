"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { Brand } from "@/components/Brand";
import pkg from "../../package.json";

const USER_KEY = "posta-kullanici";
const THEME_KEY = "posta-tema";

const POINTS = [
  { title: "Rakamlar kataloğunuzdan gelir",
    icon: <path d="M4 7h16M4 12h16M4 17h10" /> },
  { title: "Emin olmadığını size bırakır",
    icon: <><circle cx="12" cy="8" r="3.2" /><path d="M5.5 20c.6-3.6 3.2-5.6 6.5-5.6s5.9 2 6.5 5.6" /></> },
  { title: "Her işlem kayıtlıdır",
    icon: <><circle cx="12" cy="12" r="8" /><path d="M12 7.5V12l3 2" /></> },
];

const cap = (t: string) => (t ? t.charAt(0).toLocaleUpperCase("tr-TR") + t.slice(1) : t);

type Step = "email" | "code";

/** Parolamı unuttum: adım 1 e-posta adresi, adım 2 gelen kod ve yeni parola. */
function Recovery({ initialEmail, onDone, onBack }: { initialEmail: string; onDone: (email: string) => void; onBack: () => void }) {
  const [step, setStep] = useState<Step>("email");
  const [email, setEmail] = useState(initialEmail.includes("@") ? initialEmail : "");
  const [code, setCode] = useState("");
  const [pw, setPw] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [resent, setResent] = useState(false);

  async function problem(res: Response | null): Promise<string> {
    if (!res) return "Sunucuya ulaşılamadı. Bağlantınızı kontrol edip tekrar deneyin.";
    if (res.status === 429) return `Çok fazla başarısız deneme. ${Math.ceil(Number(res.headers.get("Retry-After") ?? 0) / 60) || 1} dakika sonra tekrar deneyin.`;
    const detail = await res.json().then((d) => String(d.detail ?? "")).catch(() => "");
    return detail ? cap(detail) + "." : "İşlem yapılamadı. Tekrar deneyin.";
  }

  async function sendCode(e?: FormEvent) {
    e?.preventDefault();
    setBusy(true); setError("");
    const res = await fetch("/api/password/forgot", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ email: email.trim() }) }).catch(() => null);
    setBusy(false);
    if (res?.ok) { setStep("code"); setResent(!!e ? false : true); return; }
    setError(await problem(res));
  }

  async function reset(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    const res = await fetch("/api/password/reset", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ email: email.trim(), code: code.trim(), new: pw }) }).catch(() => null);
    setBusy(false);
    if (res?.ok) { onDone(email.trim()); return; }
    setError(await problem(res));
  }

  return (
    <form onSubmit={step === "email" ? sendCode : reset}>
      <div className="login-mobile-brand"><Brand href="/login" /></div>
      <h1>Parolanızı yenileyin</h1>
      <p className="login-lead">{step === "email"
        ? "Hesabınıza kayıtlı e-posta adresini yazın; size 6 haneli bir kod gönderelim."
        : `Bu adres kayıtlıysa ${email.trim()} adresine kod gönderdik. Kod 15 dakika geçerlidir; gelen kutunuzda yoksa istenmeyen klasörüne de bakın.`}</p>

      <div className="field">
        <label htmlFor="rec-email">E-posta adresi</label>
        <input id="rec-email" type="email" autoComplete="email" autoCapitalize="none" spellCheck={false} required autoFocus={step === "email"}
          value={email} onChange={(e) => setEmail(e.target.value)} readOnly={step === "code"} />
      </div>

      {step === "code" && (
        <>
          <div className="field">
            <label htmlFor="rec-code">Kod</label>
            <input id="rec-code" inputMode="numeric" pattern="[0-9]*" maxLength={6} autoComplete="one-time-code" required autoFocus
              value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} aria-describedby={error ? "rec-error" : undefined} aria-invalid={error ? true : undefined} />
          </div>
          <div className="field">
            <label htmlFor="rec-pw">Yeni parola</label>
            <div className="pw">
              <input id="rec-pw" type={show ? "text" : "password"} autoComplete="new-password" required minLength={12} value={pw} onChange={(e) => setPw(e.target.value)} />
              <button type="button" className="pw-toggle" onClick={() => setShow(!show)} aria-pressed={show} aria-label={show ? "Parolayı gizle" : "Parolayı göster"}>{show ? "Gizle" : "Göster"}</button>
            </div>
            <p className="help">En az 12 karakter.</p>
          </div>
        </>
      )}

      <div id="rec-error" aria-live="polite">{error && <div className="notice error" role="alert">{error}</div>}</div>
      {resent && !error && <div className="notice ok" role="status">Kod yeniden gönderildi (adres kayıtlıysa).</div>}

      <button className="primary login-submit" type="submit" disabled={busy}>
        {busy && <span className="spinner" aria-hidden="true" />}
        {step === "email" ? (busy ? "Gönderiliyor…" : "Kod gönder") : (busy ? "Kaydediliyor…" : "Parolayı belirle")}
      </button>
      <div className="login-extra" style={{ marginTop: "var(--space-4)", marginBottom: 0 }}>
        <button type="button" className="linkbtn" onClick={onBack}>Girişe dön</button>
        {step === "code" && <button type="button" className="linkbtn" disabled={busy} onClick={() => void sendCode()}>Kodu yeniden gönder</button>}
      </div>
    </form>
  );
}

export default function LoginPage() {
  const [mode, setMode] = useState<"login" | "recover">("login");
  const [mailReset, setMailReset] = useState(false);
  const [notice, setNotice] = useState("");
  const [prefill, setPrefill] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [show, setShow] = useState(false);
  const [caps, setCaps] = useState(false);
  const [remember, setRemember] = useState(false);
  const [help, setHelp] = useState(false);
  const [dark, setDark] = useState(false);
  const [greet, setGreet] = useState("");
  const [date, setDate] = useState("");
  const userRef = useRef<HTMLInputElement>(null);
  const passRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const now = new Date(), h = now.getHours();
    setGreet(h < 6 ? "İyi geceler" : h < 12 ? "Günaydın" : h < 18 ? "İyi günler" : "İyi akşamlar");
    setDate(now.toLocaleDateString("tr-TR", { weekday: "long", day: "numeric", month: "long" }));
    setDark(document.documentElement.getAttribute("data-theme") === "dark" || (!document.documentElement.getAttribute("data-theme") && window.matchMedia("(prefers-color-scheme: dark)").matches));
    fetch("/api/login/options").then((r) => r.json()).then((o) => setMailReset(!!o.reset_by_mail)).catch(() => setMailReset(false));
    try {
      const saved = localStorage.getItem(USER_KEY);
      if (saved && userRef.current) { userRef.current.value = saved; setRemember(true); passRef.current?.focus(); }
    } catch { /* tarayıcı saklamaya izin vermiyor */ }
  }, []);

  useEffect(() => { if (mode === "login" && prefill) passRef.current?.focus(); }, [mode, prefill]);

  function toggleTheme() {
    const next = dark ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem(THEME_KEY, next); } catch { /* saklanamadı */ }
    setDark(!dark);
  }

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
      try { if (remember) localStorage.setItem(USER_KEY, String(form.get("username") ?? "").trim()); else localStorage.removeItem(USER_KEY); } catch { /* saklanamadı */ }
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
      setError(mailReset ? "Kullanıcı adı, e-posta veya parola hatalı. Parolanızı unuttuysanız “Parolamı unuttum” bağlantısını kullanın."
        : "Kullanıcı adı veya parola hatalı. Parolanızı unuttuysanız yöneticinize başvurun.");
      passRef.current?.select();
    }
  }

  return (
    <main className="login">
      <section className="login-hero" aria-label="Posta Asistan hakkında">
        <div className="login-logo"><Brand href="/login" /></div>
        <div className="login-hero-in">
          <h2 className="login-claim">Müşteri maillerine hızlı, doğru ve <span className="login-accent">kayıtlı cevap.</span></h2>
          <p className="login-sub">Gelen maili anlar, kataloğunuza bakar, cevabı yazar. Siz yalnızca emin olmadıklarını onaylarsınız.</p>

          <figure className="login-mock" aria-label="Örnek ekran: onay bekleyen cevap">
            <div className="mock-bar"><span>Onay bekleyen cevap</span><em>Örnek ekran</em></div>
            <div className="mock-row"><small>Müşteri yazdı</small><p>3 mm 16 mm paslanmaz vida var mı? 200 adet fiyatı nedir?</p></div>
            <div className="mock-row reply"><small>Asistanın cevabı</small>
              <p>Vida 3 mm x 16 mm paslanmaz (V-0316) stokumuzda mevcuttur. Birim fiyat: 1,20 TL + %20 KDV. 200 adet için toplam: 240,00 TL + %20 KDV.</p>
              <span className="mock-ok">Fiyat ve stok kataloğunuzdan doğrulandı</span></div>
            <div className="mock-actions"><span>Düzenle</span><span className="go">Onayla ve gönder</span></div>
          </figure>

          <ul className="login-points">
            {POINTS.map((p) => (
              <li key={p.title}>
                <span className="login-ico" aria-hidden="true">
                  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{p.icon}</svg>
                </span>
                <strong>{p.title}</strong>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section className="login-card" aria-label="Giriş">
        <div className="login-tools">
          <button type="button" onClick={toggleTheme} aria-pressed={dark} aria-label={dark ? "Açık temaya geç" : "Koyu temaya geç"}>{dark ? "Açık tema" : "Koyu tema"}</button>
        </div>
        {mode === "recover" ? (
          <Recovery initialEmail={userRef.current?.value ?? ""} onBack={() => setMode("login")}
            onDone={(addr) => { setPrefill(addr); setNotice("Parolanız belirlendi. Yeni parolanızla giriş yapabilirsiniz."); setMode("login"); }} />
        ) : (
        <form onSubmit={submit}>
          <div className="login-mobile-brand"><Brand href="/login" /></div>
          <p className="login-date" aria-hidden="true">{date}</p>
          <h1>{greet ? `${greet}, hoş geldiniz` : "Hoş geldiniz"}</h1>
          <p className="login-lead">{mailReset ? "Kullanıcı adınız ya da e-posta adresinizle giriş yapın." : "Yöneticinin size verdiği kullanıcı adı ve parola ile giriş yapın."}</p>
          {notice && <div className="notice ok" role="status">{notice}</div>}

          <div className="field">
            <label htmlFor="username">{mailReset ? "Kullanıcı adı veya e-posta" : "Kullanıcı adı"}</label>
            <input ref={userRef} id="username" name="username" defaultValue={prefill} autoComplete="username" autoCapitalize="none" spellCheck={false} required autoFocus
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

          <div className="login-extra">
            <label className="check"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> Kullanıcı adımı hatırla</label>
            <button type="button" className="linkbtn" aria-expanded={mailReset ? undefined : help} aria-controls={mailReset ? undefined : "login-help"}
              onClick={() => (mailReset ? setMode("recover") : setHelp(!help))}>Parolamı unuttum</button>
          </div>
          {help && !mailReset && (
            <div className="login-help" id="login-help">
              <p><strong>Parolanızı unuttuysanız:</strong> yöneticinize başvurun; Kullanıcılar sayfasından parolanızı sıfırlayabilir, size geçici bir parola verir.</p>
              <p>Yönetici hesabının parolasını unuttuysanız, programın kurulu olduğu bilgisayarda <code>posta yonetici --sifirla</code> komutunu çalıştırın.</p>
            </div>
          )}

          <div id="login-error" aria-live="polite">{error && <div className="notice error" role="alert">{error}</div>}</div>

          <button className="primary login-submit" type="submit" disabled={busy}>
            {busy && <span className="spinner" aria-hidden="true" />}
            {busy ? "Giriş yapılıyor…" : "Giriş yap"}
          </button>
          <p className="login-foot">Bu panel yalnızca yetkili kullanıcılar içindir.</p>
          <div className="login-meta"><span>Sürüm {pkg.version}</span><span aria-hidden="true">·</span><span>Yardım için yöneticinize başvurun</span></div>
        </form>
        )}
      </section>
    </main>
  );
}
