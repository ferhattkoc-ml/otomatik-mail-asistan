"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Loading, Notice, PageHead, Table } from "@/components/ui";
import { UsersTabs } from "@/components/UsersTabs";
import { api, RolesView, send, Unauthorized, UserRow } from "@/lib/api";

export default function UsersPage() {
  const [users, setUsers] = useState<UserRow[] | null>(null);
  const [roles, setRoles] = useState<RolesView["roles"]>([]);
  const [me, setMe] = useState("");
  const [temp, setTemp] = useState<{ username: string; password: string } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<{ username: string; value: string } | null>(null);

  const load = useCallback(async () => {
    try { setUsers(await api<UserRow[]>("/api/users")); setRoles((await api<RolesView>("/api/roles")).roles); setMe((await api<{ username: string }>("/api/me")).username); }
    catch (e) { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Kullanıcılar alınamadı."); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function run(fn: () => Promise<unknown>, failure = "İşlem yapılamadı.") {
    setBusy(true); setError("");
    try { await fn(); await load(); } catch { setError(failure); }
    setBusy(false);
  }
  const reset = (u: string) => {
    if (!confirm(`${u} için yeni geçici parola üretilsin mi? Açık oturumları kapanır.`)) return;
    void run(async () => { const r = await send<{ temporary_password: string }>("POST", `/api/users/${encodeURIComponent(u)}/reset`, {}); setTemp({ username: u, password: r.temporary_password }); });
  };

  if (!users) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  return (
    <>
      <PageHead title="Kullanıcılar" lead="Panele girebilecek kişiler ve her birinin rolü. Hangi rolün nelere erişeceğini “Roller ve yetkiler” sekmesinde siz belirlersiniz." />
      <UsersTabs />
      {error && <Notice kind="error">{error}</Notice>}
      {temp && (
        <Notice kind="warn" title={`${temp.username} için geçici parola (yalnız şimdi gösterilir)`}>
          <div style={{ fontFamily: "monospace", fontSize: 20, margin: "8px 0", userSelect: "all" }}>{temp.password}</div>
          Kullanıcıya güvenli bir yolla iletin; ilk girişte kendi parolasını belirler. <button className="small" onClick={() => setTemp(null)}>Kapat</button>
        </Notice>
      )}
      <div className="actions" style={{ marginTop: 0, marginBottom: 16 }}><Link href="/kullanicilar/yeni" className="btn primary">Kullanıcı ekle</Link></div>
      <Table>
        <thead><tr><th>Kullanıcı</th><th>E-posta</th><th>Rol</th><th>Durum</th><th></th></tr></thead>
        <tbody>
          {users.map((u) => (
            <tr key={u.username}>
              <td><div className="userline"><span className="avatar" aria-hidden="true">{u.username.slice(0, 1).toUpperCase()}</span><div><strong>{u.username}</strong>{u.username === me && <> <span className="badge accent">siz</span></>}</div></div></td>
              <td>
                {editing?.username === u.username ? (
                  <form className="actions" style={{ margin: 0 }} onSubmit={(e) => { e.preventDefault(); const v = editing.value.trim(); void run(async () => { await send("PUT", `/api/users/${encodeURIComponent(u.username)}`, { email: v }); setEditing(null); }, "E-posta kaydedilemedi. Adres geçerli olmalı ve başka hesapta kayıtlı olmamalı."); }}>
                    <input type="email" aria-label={`${u.username} e-posta adresi`} value={editing.value} autoFocus maxLength={254} style={{ minWidth: 220 }}
                      onChange={(e) => setEditing({ username: u.username, value: e.target.value })} />
                    <button className="small primary" type="submit" disabled={busy}>Kaydet</button>
                    <button className="small" type="button" onClick={() => setEditing(null)}>Vazgeç</button>
                  </form>
                ) : (
                  <>{u.email || <span style={{ color: "var(--text-muted)" }}>Yok</span>}{" "}
                    <button className="small" disabled={busy} onClick={() => setEditing({ username: u.username, value: u.email })}>{u.email ? "Değiştir" : "Ekle"}</button></>
                )}
              </td>
              <td>
                <select aria-label={`${u.username} rolü`} value={u.role === "custom" ? `c${u.role_id}` : u.role} disabled={busy} style={{ minWidth: 170 }}
                        onChange={(e) => {
                          const v = e.target.value;
                          const body = v.startsWith("c") ? { role_id: Number(v.slice(1)) } : { role: v };
                          void run(() => send("PUT", `/api/users/${encodeURIComponent(u.username)}`, body), "Rol değiştirilemedi (son etkin yönetici düşürülemez).");
                        }}>
                  {roles.filter((r) => r.builtin).map((r) => <option key={r.key} value={r.key}>{r.name}</option>)}
                  {roles.some((r) => !r.builtin) && <optgroup label="Özel roller">{roles.filter((r) => !r.builtin).map((r) => <option key={r.id} value={`c${r.id}`}>{r.name}</option>)}</optgroup>}
                </select>
              </td>
              <td>{u.active ? <span className="badge ok">Etkin</span> : <span className="badge danger">Kapalı</span>}{u.must_change && <> <span className="badge warn">parolasını henüz değiştirmedi</span></>}</td>
              <td className="num"><div className="actions" style={{ margin: 0, justifyContent: "flex-end" }}>
                <button className="small" disabled={busy} onClick={() => reset(u.username)}>Parolayı sıfırla</button>
                {u.username !== me && <button className="small" disabled={busy}
                  onClick={() => run(() => send("PUT", `/api/users/${encodeURIComponent(u.username)}`, { active: !u.active }), "Durum değiştirilemedi (son etkin yönetici kapatılamaz).")}>{u.active ? "Erişimi kapat" : "Erişimi aç"}</button>}
              </div></td>
            </tr>
          ))}
        </tbody>
      </Table>
    </>
  );
}
