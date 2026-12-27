"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Empty, Loading, Notice, PageHead, SidePanel } from "@/components/ui";
import { UsersTabs } from "@/components/UsersTabs";
import { api, ApiError, Area, Level, RoleInfo, RolesView, send, Unauthorized } from "@/lib/api";

const LEVEL_LABEL: Record<string, string> = { view: "görür", edit: "düzenler" };

export default function RolesPage() {
  const [view, setView] = useState<RolesView | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [editing, setEditing] = useState<RoleInfo | "new" | null>(null);

  const load = useCallback(async () => {
    try { setView(await api<RolesView>("/api/roles")); }
    catch (e) { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Roller alınamadı (bu sayfa yalnız yöneticiye açıktır)."); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function remove(r: RoleInfo) {
    if (!confirm(`"${r.name}" rolü silinsin mi?`)) return;
    setError(""); setMessage("");
    try { await send("DELETE", `/api/roles/${r.id}`, undefined); setMessage(`"${r.name}" rolü silindi.`); await load(); }
    catch (e) { setError(e instanceof ApiError && e.detail ? e.detail : "Silinemedi."); }
  }

  if (!view) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const label = (k: string) => view.areas.find((a) => a.key === k)?.label ?? k;
  return (
    <>
      <PageHead title="Kullanıcılar" lead="Her rol için hangi alanların görüneceğini ve düzenlenebileceğini siz belirlersiniz. Kullanıcı ve rol yönetimi her zaman yalnız yöneticide kalır." />
      <UsersTabs />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      <div className="actions" style={{ marginTop: 0 }}><button className="primary" onClick={() => setEditing("new")}>+ Rol oluştur</button></div>

      <div className="rolegrid">
        {view.roles.map((r) => {
          const entries = Object.entries(r.permissions);
          return (
            <article className="rolecard" key={r.id ?? r.key}>
              <header>
                <h3>{r.name}</h3>
                {r.builtin && <span className="badge">yerleşik</span>}
              </header>
              <p className="help" style={{ margin: "0 0 10px" }}>{r.description || "Açıklama yok."}</p>
              <div className="chiprow" style={{ marginBottom: 12 }}>
                {r.key === "admin" ? <span className="chip static">Tüm alanlar</span>
                  : entries.length === 0 ? <span className="muted">İzin yok</span>
                  : entries.map(([k, lv]) => <span key={k} className={`chip static ${lv === "edit" ? "edit" : ""}`}>{label(k)} · {LEVEL_LABEL[lv]}</span>)}
              </div>
              <footer>
                <span className="muted">{r.user_count} kullanıcı</span>
                {r.builtin ? <span className="muted">Değiştirilemez</span> : (
                  <span className="actions" style={{ margin: 0 }}>
                    <button className="small" onClick={() => setEditing(r)}>Düzenle</button>
                    <button className="small" onClick={() => remove(r)}>Sil</button>
                  </span>
                )}
              </footer>
            </article>
          );
        })}
      </div>
      {view.roles.every((r) => r.builtin) && <Empty title="Henüz özel rol yok">&quot;+ Rol oluştur&quot; ile örneğin yalnızca katalog düzenleyen bir &quot;Stok sorumlusu&quot; rolü tanımlayın.</Empty>}

      {editing && <RoleEditor areas={view.areas} role={editing === "new" ? null : editing} onClose={() => setEditing(null)}
        onSaved={(msg) => { setEditing(null); setMessage(msg); void load(); }} />}
    </>
  );
}

function RoleEditor({ areas, role, onClose, onSaved }: { areas: Area[]; role: RoleInfo | null; onClose: () => void; onSaved: (msg: string) => void }) {
  const [name, setName] = useState(role?.name ?? "");
  const [description, setDescription] = useState(role?.description ?? "");
  const [perms, setPerms] = useState<Record<string, Level | "">>(() => ({ ...(role?.permissions ?? {}) }));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const groups = useMemo(() => { const g: Record<string, Area[]> = {}; areas.forEach((a) => (g[a.group] ??= []).push(a)); return Object.entries(g); }, [areas]);
  const chosen = Object.values(perms).filter(Boolean).length;
  const set = (k: string, v: Level | "") => setPerms((cur) => ({ ...cur, [k]: v }));

  async function save() {
    setBusy(true); setError("");
    const body = { name: name.trim(), description: description.trim(), permissions: Object.fromEntries(Object.entries(perms).filter(([, v]) => v)) };
    try {
      if (role) await send("PUT", `/api/roles/${role.id}`, body); else await send("POST", "/api/roles", body);
      onSaved(role ? `"${body.name}" rolü güncellendi. Bu roldeki kullanıcılar için hemen geçerli olur.` : `"${body.name}" rolü oluşturuldu. Kullanıcılar sayfasından birine atayabilirsiniz.`);
    } catch (e) { setError(e instanceof ApiError && e.detail ? e.detail : "Kaydedilemedi."); setBusy(false); }
  }

  return (
    <SidePanel title={role ? "Rolü düzenle" : "Yeni rol"} subtitle="Hangi alanlara erişsin?" onClose={onClose}>
      {error && <Notice kind="error">{error}</Notice>}
      <div className="field"><label htmlFor="rname">Rol adı</label>
        <input id="rname" value={name} maxLength={40} autoFocus onChange={(e) => setName(e.target.value)} placeholder="Örn. Stok sorumlusu" /></div>
      <div className="field"><label htmlFor="rdesc">Açıklama (isteğe bağlı)</label>
        <input id="rdesc" value={description} maxLength={160} onChange={(e) => setDescription(e.target.value)} placeholder="Bu rol ne için?" /></div>

      <div className="permhead">
        <strong>İzinler</strong>
        <span className="actions" style={{ margin: 0 }}>
          <button type="button" className="small" onClick={() => setPerms(Object.fromEntries(areas.map((a) => [a.key, "view"])))}>Hepsini görüntüle</button>
          <button type="button" className="small" onClick={() => setPerms({})}>Temizle</button>
        </span>
      </div>
      {groups.map(([group, list]) => (
        <section key={group} className="permgroup">
          <h4>{group}</h4>
          {list.map((a) => (
            <div className="permrow" key={a.key}>
              <div className="permtext">
                <strong>{a.label}{a.sensitive && <span className="badge warn" title="Düzenleme yetkisini dikkatle verin">dikkat</span>}</strong>
                <span className="help">{a.hint}</span>
              </div>
              <div className="seg" role="radiogroup" aria-label={`${a.label} izni`}>
                {([["", "Yok"], ["view", "Görüntüle"], ["edit", "Düzenle"]] as [Level | "", string][]).map(([v, l]) => (
                  <label key={v || "none"} className={(perms[a.key] ?? "") === v ? (v === "" ? "on none" : "on") : ""}>
                    <input type="radio" name={`p-${a.key}`} checked={(perms[a.key] ?? "") === v} onChange={() => set(a.key, v)} />{l}
                  </label>
                ))}
              </div>
            </div>
          ))}
        </section>
      ))}
      <div className="actions savebar" style={{ position: "sticky" }}>
        <button className="primary" disabled={busy || name.trim().length < 2 || chosen === 0} onClick={save}>{busy ? "Kaydediliyor…" : "Kaydet"}</button>
        <button disabled={busy} onClick={onClose}>Vazgeç</button>
        <span className="help" style={{ margin: 0 }}>{chosen} alan seçili</span>
      </div>
      <p className="help">Kullanıcı ve rol yönetimi bu listede yoktur; yalnız yönetici yapabilir. Düzenle seviyesi görüntülemeyi de kapsar.</p>
    </SidePanel>
  );
}
