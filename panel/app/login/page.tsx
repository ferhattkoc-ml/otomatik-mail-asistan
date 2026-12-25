"use client";

import { FormEvent, useState } from "react";
import { Brand } from "@/components/Brand";

export default function LoginPage() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    const res = await fetch("/api/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ username: form.get("username"), password: form.get("password") }),
    });
    if (res.ok) {
      const me = await fetch("/api/me").then((r) => r.json()).catch(() => ({ must_change: false }));
      window.location.href = me.must_change ? "/parola" : "/";
      return;
    }
    setBusy(false);
    if (res.status === 429) {
      const wait = Math.ceil(Number(res.headers.get("Retry-After") ?? 0) / 60);
      setError(`Çok fazla başarısız deneme. ${wait || 1} dakika sonra tekrar deneyin.`);
    } else {
      setError("Kullanıcı adı veya parola hatalı.");
    }
  }

  return (
    <main className="login">
      <form onSubmit={submit}>
        <Brand href="/login" />
        <h1>Giriş yapın</h1>
        <p className="hint" style={{ margin: "4px 0 20px" }}>Yöneticinin size verdiği kullanıcı adı ve parolayı yazın.</p>
        <div className="field">
          <label htmlFor="username">Kullanıcı adı</label>
          <input id="username" name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} required autoFocus />
        </div>
        <div className="field">
          <label htmlFor="password">Parola</label>
          <input id="password" name="password" type="password" autoComplete="current-password" required />
        </div>
        {error && <div className="notice error" role="alert">{error}</div>}
        <button className="primary" type="submit" disabled={busy} style={{ width: "100%" }}>
          {busy ? "Giriliyor…" : "Giriş yap"}
        </button>
      </form>
    </main>
  );
}
