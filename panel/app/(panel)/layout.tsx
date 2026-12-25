"use client";

import { usePathname } from "next/navigation";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api, HEALTH_LABEL, Health, Me, Notices, PasswordChangeRequired, ROLE_LABEL, Settings, Unauthorized } from "@/lib/api";

// Menü yalnız hazır ekranları gösterir; yeni ekran eklenince buraya satır eklenir.
// `admin: true` olanlar yalnız yöneticiye görünür (API de aynı kuralı uygular).
const NAV = [
  { href: "/", label: "Bugün", admin: false },
  { href: "/bildirimler", label: "Bildirimler", admin: false },
  { href: "/talepler", label: "Talepler", admin: false },
  { href: "/kuyruk", label: "Kuyruk", admin: false },
  { href: "/katalog", label: "Katalog", admin: true },
  { href: "/istatistik", label: "İstatistik", admin: false },
  { href: "/maliyet", label: "Maliyet", admin: true },
  { href: "/kullanicilar", label: "Kullanıcılar", admin: true },
  { href: "/gizlilik", label: "Gizlilik", admin: true },
  { href: "/ayarlar", label: "Ayarlar", admin: true },
];

export default function PanelLayout({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const [me, setMe] = useState<Me | null>(null);
  const [auto, setAuto] = useState<boolean | null>(null);
  const [notices, setNotices] = useState(0);
  const [health, setHealth] = useState<Health | null>(null);

  // Dikkat bekleyen iş sayısı: dakikada bir yenilenir.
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
        api<Settings>("/api/settings").then((st) => setAuto(st.auto_send.enabled)).catch((e) => {
          if (e instanceof PasswordChangeRequired) window.location.href = "/parola";
        });
      })
      .catch((e) => {
        if (e instanceof Unauthorized) window.location.href = "/login";
      });
  }, []);

  async function logout() {
    await fetch("/api/logout", { method: "POST" });
    window.location.href = "/login";
  }

  if (!me) return null;
  const isAdmin = me.role === "admin";
  const adminOnly = NAV.some((n) => n.admin && path.startsWith(n.href));
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">Posta Asistan</div>
        <nav className="nav" aria-label="Ana menü">
          {NAV.filter((n) => isAdmin || !n.admin).map((n) => (
            <Link key={n.href} href={n.href} aria-current={path === n.href || (n.href !== "/" && path.startsWith(n.href)) ? "page" : undefined}>
              {n.label}
              {n.href === "/bildirimler" && notices > 0 && <span className="badge" aria-label={`${notices} bekleyen`}> {notices}</span>}
            </Link>
          ))}
        </nav>
        <div>
          {health && (
            <div className={`statusline ${health.state === "calisiyor" ? "on" : health.state === "baslamadi" ? "" : "off"}`} role="status">
              {HEALTH_LABEL[health.state]}
              {health.state === "calisiyor" && health.last_mail_at > 0 && (
                <div className="hint">Son mail: {new Date(health.last_mail_at * 1000).toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" })}</div>
              )}
              {health.state === "ayar_eksik" && <div className="hint">{health.note}</div>}
              {health.fetch_error && <div className="hint">Kutu hatası: {health.fetch_error}</div>}
            </div>
          )}
          {auto !== null && (
            <Link href={isAdmin ? "/ayarlar" : "/"} className={`statusline ${auto ? "on" : "off"}`}>
              Otomatik gönderim: {auto ? "açık" : "KAPALI"}
            </Link>
          )}
          <div style={{ color: "var(--text-muted)", fontSize: 13, marginBottom: 8 }}>{me.username} · {ROLE_LABEL[me.role]}</div>
          <div className="actions" style={{ marginTop: 0 }}>
            <Link href="/parola">Parolam</Link>
            <button onClick={logout}>Çıkış</button>
          </div>
        </div>
      </aside>
      <main className="main">
        {adminOnly && !isAdmin ? <p className="warn" role="alert">Bu ekran için yönetici yetkisi gerekir.</p> : children}
      </main>
    </div>
  );
}
