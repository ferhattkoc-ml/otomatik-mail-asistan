"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, ROLE_LABEL, send, Unauthorized, UserRow } from "@/lib/api";

export default function UsersPage() {
  const [users, setUsers] = useState<UserRow[] | null>(null);
  const [me, setMe] = useState("");
  const [temp, setTemp] = useState<{ username: string; password: string } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setUsers(await api<UserRow[]>("/api/users"));
      setMe((await api<{ username: string }>("/api/me")).username);
    } catch (e) {
      if (e instanceof Unauthorized) window.location.href = "/login";
      else setError("Kullanıcılar alınamadı.");
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function run(fn: () => Promise<unknown>, failure = "İşlem yapılamadı.") {
    setBusy(true); setError("");
    try { await fn(); await load(); } catch { setError(failure); }
    setBusy(false);
  }

  function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    void run(async () => {
      const r = await send<{ username: string; temporary_password: string }>("POST", "/api/users",
        { username: String(f.get("username")).trim(), role: f.get("role") });
      setTemp({ username: r.username, password: r.temporary_password });
      form.reset();
    }, "Kullanıcı eklenemedi. Ad 3-64 karakter olmalı, boşluk içermemeli ve daha önce kullanılmamış olmalı.");
  }

  const reset = (u: string) => {
    if (!confirm(`${u} için yeni geçici parola üretilsin mi? Açık oturumları kapanır.`)) return;
    void run(async () => {
      const r = await send<{ temporary_password: string }>("POST", `/api/users/${encodeURIComponent(u)}/reset`, {});
      setTemp({ username: u, password: r.temporary_password });
    });
  };

  if (!users) return error ? <p className="error" role="alert">{error}</p> : <p>Yükleniyor…</p>;
  return (
    <>
      <h1>Kullanıcılar</h1>
      {error && <p className="error" role="alert">{error}</p>}
      {temp && (
        <div className="card alert" role="status" style={{ marginBottom: "var(--space-4)" }}>
          <strong>{temp.username}</strong> için geçici parola (yalnız şimdi gösterilir, kullanıcıya güvenli bir yolla iletin):
          <div className="value" style={{ fontFamily: "monospace", fontSize: 20, userSelect: "all" }}>{temp.password}</div>
          <div className="hint">Kullanıcı ilk girişte kendi parolasını belirlemek zorundadır.</div>
          <button onClick={() => setTemp(null)}>Kapat</button>
        </div>
      )}
      <table>
        <thead><tr><th>Kullanıcı</th><th>Rol</th><th>Durum</th><th></th></tr></thead>
        <tbody>
          {users.map((u) => (
            <tr key={u.username}>
              <td>{u.username}{u.username === me && <span className="badge"> siz</span>}</td>
              <td>
                <select aria-label={`${u.username} rolü`} value={u.role} disabled={busy}
                        onChange={(e) => run(() => send("PUT", `/api/users/${encodeURIComponent(u.username)}`, { role: e.target.value }),
                                             "Rol değiştirilemedi (son etkin yönetici düşürülemez).")}>
                  <option value="admin">{ROLE_LABEL.admin}</option>
                  <option value="operator">{ROLE_LABEL.operator}</option>
                </select>
              </td>
              <td>{u.active ? "Etkin" : "Kapalı"}{u.must_change && " · parolasını değiştirmedi"}</td>
              <td>
                <div className="actions" style={{ marginTop: 0 }}>
                  <button disabled={busy} onClick={() => reset(u.username)}>Parolayı sıfırla</button>
                  {u.username !== me && (
                    <button disabled={busy}
                            onClick={() => run(() => send("PUT", `/api/users/${encodeURIComponent(u.username)}`, { active: !u.active }),
                                               "Durum değiştirilemedi (son etkin yönetici kapatılamaz).")}>
                      {u.active ? "Kapat" : "Aç"}
                    </button>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Kullanıcı ekle</h2>
      <form className="card" onSubmit={add}>
        <div className="formgrid">
          <div className="field">
            <label htmlFor="username">Kullanıcı adı</label>
            <input id="username" name="username" required minLength={3} maxLength={64} autoComplete="off" />
          </div>
          <div className="field">
            <label htmlFor="role">Rol</label>
            <select id="role" name="role" defaultValue="operator">
              <option value="operator">{ROLE_LABEL.operator} (talep, kuyruk, devralma)</option>
              <option value="admin">{ROLE_LABEL.admin} (ayar, katalog, kullanıcı, maliyet)</option>
            </select>
          </div>
        </div>
        <div className="actions"><button className="primary" type="submit" disabled={busy}>Ekle ve geçici parola üret</button></div>
        <p className="hint">Sistem e-posta göndermediği için geçici parolayı siz iletirsiniz. Kullanıcı ilk girişte değiştirir.</p>
      </form>
    </>
  );
}
