"use client";

import { usePathname } from "next/navigation";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Brand } from "@/components/Brand";
import { api, HEALTH_LABEL, Health, Me, Notices, PasswordChangeRequired, roleLabel, Settings, Unauthorized } from "@/lib/api";

// Menü gruplu: günlük iş en üstte, yönetim en altta. `area` rolün izin alanıdır (boş: herkese açık); "yonetici" yalnız yöneticiye.
// Görünürlük yalnız kolaylıktır; asıl yetki denetimi API'dedir.
const GROUPS = [
  { title: "Günlük iş", items: [
    { href: "/", label: "Bugün", area: "" },
    { href: "/bildirimler", label: "Bildirimler", area: "" },
    { href: "/talepler", label: "Müşteri talepleri", area: "talepler" },
    { href: "/kuyruk", label: "Giden mailler", area: "giden" },
    { href: "/musteriler", label: "Müşteriler", area: "musteriler" },
  ] },
  { title: "Ürün bilgisi", items: [{ href: "/katalog", label: "Katalog", area: "katalog" }, { href: "/baglanti", label: "Stok programı", area: "stok" }, { href: "/firma-bilgileri", label: "Firma bilgileri", area: "firma" }, { href: "/musteri-fiyatlari", label: "Müşteri fiyatları", area: "musteri_fiyat" }] },
  { title: "Raporlar", items: [
    { href: "/istatistik", label: "Özet", area: "istatistik" },
    { href: "/istatistik/konular", label: "Konular ve nedenler", area: "istatistik" },
    { href: "/istatistik/haftalik", label: "Haftalık özet", area: "istatistik" },
    { href: "/maliyet", label: "Maliyet", area: "maliyet" },
  ] },
  { title: "Yönetim", items: [
    { href: "/kullanicilar", label: "Kullanıcılar ve roller", area: "yonetici" },
    { href: "/gizlilik", label: "Gizlilik", area: "gizlilik" },
    { href: "/gecmis", label: "Etkinlik geçmişi", area: "gecmis" },
    { href: "/ayarlar/model", label: "Yapay zekâ servisi", area: "ayarlar" },
    { href: "/ayarlar", label: "Ayarlar", area: "ayarlar" },
  ] },
];
const ALL = GROUPS.flatMap((g) => g.items);

export default function PanelLayout({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const [me, setMe] = useState<Me | null>(null);
  const [auto, setAuto] = useState<boolean | null>(null);
  const [notices, setNotices] = useState(0);
  const [health, setHealth] = useState<Health | null>(null);
  const [open, setOpen] = useState(false);
  const [needsSetup, setNeedsSetup] = useState(false);
  const [dark, setDark] = useState(false);

  useEffect(() => {
    const t = document.documentElement.getAttribute("data-theme");
    setDark(t === "dark" || (!t && window.matchMedia("(prefers-color-scheme: dark)").matches));
  }, []);

  function toggleTheme() {
    const next = dark ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("posta-tema", next); } catch { /* saklanamadı */ }
    setDark(!dark);
  }

  useEffect(() => { setOpen(false); }, [path]);

  // Dikkat bekleyen iş sayısı ve asistan durumu: dakikada bir yenilenir.
  useEffect(() => {
    if (!me) return;
    const tick = () => {
      api<Notices>("/api/notifications").then((n) => setNotices(n.count)).catch(() => {});
      api<Health>("/api/health").then(setHealth).catch(() => {});
    };
    tick();
    const t = setInterval(tick, 60000);
    return () => clearInterval(t);
  }, [me]);

  useEffect(() => {
    api<Me>("/api/me")
      .then((m) => {
        if (m.must_change) { window.location.href = "/parola"; return; }
        setMe(m);
        if (m.role === "admin" || m.permissions?.ayarlar) {
          api<Settings>("/api/settings").then((st) => {
            setAuto(st.auto_send.enabled);
            const p = st.providers.find((x) => x.id === st.provider);
            setNeedsSetup(!(p?.key_set && st.company_name.trim() && ((st.mailbox.values && st.mailbox.password_set) || st.oauth.connected)));
          }).catch((e) => { if (e instanceof PasswordChangeRequired) window.location.href = "/parola"; });
        }
      })
      .catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; });
  }, []);

  async function logout() {
    await fetch("/api/logout", { method: "POST" });
    window.location.href = "/login";
  }

  if (!me) return null;
  const isAdmin = me.role === "admin";
  const allowed = (area: string) => area === "" || (area === "yonetici" ? isAdmin : isAdmin || !!me.permissions?.[area]);
  // Bu sayfa için gereken alan: yola en uzun uyan menü öğesi (Başlarken ayarlar alanındadır).
  const match = [...ALL].sort((a, b) => b.href.length - a.href.length).find((n) => n.href !== "/" && path.startsWith(n.href));
  const needed = path.startsWith("/baslarken") ? "ayarlar" : match?.area ?? "";
  const blocked = !allowed(needed);
  const active = (href: string) => path === href || (href !== "/" && href !== "/istatistik" && path.startsWith(href) && !(href === "/ayarlar" && path.startsWith("/ayarlar/model")));
  return (
    <div className="shell">
      <aside className={`sidebar${open ? " open" : ""}`}>
        <Brand />
        <button className="menu-toggle" aria-expanded={open} aria-controls="ana-menu" onClick={() => setOpen(!open)}>{open ? "Kapat" : "Menü"}</button>
        <div className="collapsible" id="ana-menu" style={{ flex: 1 }}>
          <nav className="nav" aria-label="Ana menü">
            {allowed("ayarlar") && me.role !== "operator" && (
              <Link href="/baslarken" aria-current={active("/baslarken") ? "page" : undefined}>
                Başlarken {needsSetup && <span className="dot" title="Tamamlanmamış adımlar var" aria-label="tamamlanmamış adımlar var" />}
              </Link>
            )}
            {GROUPS.map((g) => {
              const items = g.items.filter((n) => allowed(n.area));
              if (!items.length) return null;
              return (
                <div key={g.title} style={{ display: "contents" }}>
                  <div className="nav-group">{g.title}</div>
                  {items.map((n) => (
                    <Link key={n.href} href={n.href} aria-current={active(n.href) ? "page" : undefined}>
                      {n.label}
                      {n.href === "/bildirimler" && notices > 0 && <span className="badge" aria-label={`${notices} bekleyen`}>{notices}</span>}
                    </Link>
                  ))}
                </div>
              );
            })}
          </nav>
          <div className="side-foot">
            {health && (
              <Link href={isAdmin ? "/baslarken" : "/"} className={`statusline ${health.state === "calisiyor" ? "on" : health.state === "baslamadi" ? "" : "off"}`} role="status">
                {HEALTH_LABEL[health.state]}
                {health.state === "calisiyor" && health.last_mail_at > 0 && (
                  <div className="hint">Son mail: {new Date(health.last_mail_at * 1000).toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" })}</div>
                )}
                {health.state === "baslamadi" && <div className="hint">Mailler işlenmiyor</div>}
                {health.state === "ayar_eksik" && <div className="hint">{health.note}</div>}
                {health.fetch_error && <div className="hint">Kutu hatası: {health.fetch_error}</div>}
              </Link>
            )}
            {auto !== null && (
              <Link href="/ayarlar/gonderim" className={`statusline ${auto ? "on" : "off"}`}>
                Otomatik gönderim: {auto ? "açık" : "KAPALI"}
              </Link>
            )}
            <div className="usercard">
              <div className="uc-top">
                <span className="avatar" aria-hidden="true">{me.username.slice(0, 1)}</span>
                <span className="who"><strong>{me.username}</strong><span>{roleLabel(me)}</span></span>
                <button className="icon" onClick={toggleTheme} aria-pressed={dark} aria-label={dark ? "Açık temaya geç" : "Koyu temaya geç"} title={dark ? "Açık tema" : "Koyu tema"}>
                  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    {dark ? <><circle cx="12" cy="12" r="4" /><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4" /></> : <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" />}
                  </svg>
                </button>
              </div>
              <div className="uc-actions">
                <Link href="/parola">
                  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="8" cy="15" r="3.5" /><path d="M10.5 12.5 19 4M16 7l2.5 2.5" /></svg>
                  Parola
                </Link>
                <button type="button" onClick={logout}>
                  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M14 4h4a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-4M10 8l-4 4 4 4M6 12h10" /></svg>
                  Çıkış
                </button>
              </div>
            </div>
          </div>
        </div>
      </aside>
      <main className="main">
        {blocked ? <div className="notice warn" role="alert">Bu sayfa için rolünüzün yetkisi yok. Gerekiyorsa yöneticiye başvurun.</div> : children}
      </main>
    </div>
  );
}
