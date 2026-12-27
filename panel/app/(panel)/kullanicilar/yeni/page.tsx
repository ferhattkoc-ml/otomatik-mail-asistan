"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { Notice, PageHead } from "@/components/ui";
import { api, RolesView, send } from "@/lib/api";

export default function NewUser() {
  const [created, setCreated] = useState<{ username: string; password: string; email: string; invited: boolean } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [roles, setRoles] = useState<RolesView["roles"]>([]);
  useEffect(() => { api<RolesView>("/api/roles").then((r) => setRoles(r.roles)).catch(() => {}); }, []);

  async function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    setBusy(true); setError("");
    try {
      const r = await send<{ username: string; email: string; invited: boolean; temporary_password?: string }>("POST", "/api/users", { username: String(f.get("username")).trim(), ...(String(f.get("role")).startsWith("c") ? { role_id: Number(String(f.get("role")).slice(1)) } : { role: f.get("role") }), email: String(f.get("email") ?? "").trim() });
      setCreated({ username: r.username, password: r.temporary_password ?? "", email: r.email, invited: r.invited }); form.reset();
    } catch { setError("Kullanıcı eklenemedi. Ad 3-64 karakter olmalı, boşluk içermemeli ve daha önce kullanılmamış olmalı; e-posta adresi geçerli olmalı ve başka hesapta kayıtlı olmamalı."); }
    setBusy(false);
  }

  return (
    <>
      <PageHead back={{ href: "/kullanicilar", label: "Kullanıcılar" }} title="Kullanıcı ekle" lead="E-posta adresi yazarsanız (ve Bağlantı sayfasında posta kutusu bağlıysa) kişiye parolasını belirleyeceği bir kod gönderilir. Adres yazmazsanız geçici parolayı kişiye siz iletirsiniz." />
      {error && <Notice kind="error">{error}</Notice>}
      {created?.invited && (
        <Notice kind="ok" title={`${created.username} eklendi. Davet gönderildi.`}>
          {created.email} adresine kod gitti. Kişi giriş sayfasında “Parolamı unuttum” bağlantısıyla kodu girip parolasını belirler. Kod 15 dakika geçerlidir; süresi dolarsa aynı yoldan yeni kod isteyebilir. <Link href="/kullanicilar">Kullanıcı listesine dön →</Link>
        </Notice>
      )}
      {created && !created.invited && (
        <Notice kind="warn" title={`${created.username} eklendi. Geçici parolası (bir daha gösterilmez):`}>
          <div style={{ fontFamily: "monospace", fontSize: 20, margin: "8px 0", userSelect: "all" }}>{created.password}</div>
          Bu parolayı güvenli bir yolla iletin. <Link href="/kullanicilar">Kullanıcı listesine dön →</Link>
        </Notice>
      )}
      <form className="card" onSubmit={add}>
        <div className="field"><label htmlFor="username">Kullanıcı adı</label>
          <input id="username" name="username" required minLength={3} maxLength={64} autoComplete="off" />
          <p className="help">3-64 karakter, boşluksuz (örn. ayse.k).</p></div>
        <div className="field"><label htmlFor="email">E-posta adresi (isteğe bağlı)</label>
          <input id="email" name="email" type="email" maxLength={254} autoComplete="off" autoCapitalize="none" />
          <p className="help">Girişte kullanıcı adı yerine de geçer; parola kodu bu adrese gider.</p></div>
        <div className="field"><label htmlFor="role">Rolü</label>
          <select id="role" name="role" defaultValue="operator">
            {roles.filter((r) => r.builtin).map((r) => <option key={r.key} value={r.key}>{r.name} — {r.description}</option>)}
            {roles.some((r) => !r.builtin) && <optgroup label="Özel roller">{roles.filter((r) => !r.builtin).map((r) => <option key={r.id} value={`c${r.id}`}>{r.name}{r.description ? ` — ${r.description}` : ""}</option>)}</optgroup>}
          </select>
          <p className="help">Yeni bir rol gerekiyorsa <Link href="/kullanicilar/roller">Roller ve yetkiler</Link> sayfasından oluşturabilirsiniz.</p></div>
        <div className="actions" style={{ marginTop: 0 }}><button className="primary" type="submit" disabled={busy}>Ekle</button></div>
      </form>
    </>
  );
}
