"use client";

import { usePathname } from "next/navigation";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api, Settings, Unauthorized } from "@/lib/api";

// Menü yalnız hazır ekranları gösterir; yeni ekran eklenince buraya satır eklenir.
const NAV = [
  { href: "/", label: "Bugün" },
  { href: "/talepler", label: "Talepler" },
  { href: "/kuyruk", label: "Kuyruk" },
  { href: "/katalog", label: "Katalog" },
  { href: "/istatistik", label: "İstatistik" },
  { href: "/maliyet", label: "Maliyet" },
  { href: "/ayarlar", label: "Ayarlar" },
];

export default function PanelLayout({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const [user, setUser] = useState<string | null>(null);
  const [auto, setAuto] = useState<boolean | null>(null);

  useEffect(() => {
    api<{ username: string }>("/api/me")
      .then((me) => {
        setUser(me.username);
        api<Settings>("/api/settings").then((st) => setAuto(st.auto_send.enabled)).catch(() => {});
      })
      .catch((e) => {
        if (e instanceof Unauthorized) window.location.href = "/login";
      });
  }, []);

  async function logout() {
    await fetch("/api/logout", { method: "POST" });
    window.location.href = "/login";
  }

  if (!user) return null;
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">Posta Asistan</div>
        <nav className="nav" aria-label="Ana menü">
          {NAV.map((n) => (
            <Link key={n.href} href={n.href} aria-current={path === n.href || (n.href !== "/" && path.startsWith(n.href)) ? "page" : undefined}>
              {n.label}
            </Link>
          ))}
        </nav>
        <div>
          {auto !== null && (
            <Link href="/ayarlar" className={`statusline ${auto ? "on" : "off"}`}>
              Otomatik gönderim: {auto ? "açık" : "KAPALI"}
            </Link>
          )}
          <div style={{ color: "var(--text-muted)", fontSize: 13, marginBottom: 8 }}>{user}</div>
          <button onClick={logout}>Çıkış</button>
        </div>
      </aside>
      <main className="main">{children}</main>
    </div>
  );
}
