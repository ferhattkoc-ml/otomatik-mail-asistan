"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

/** Kullanıcılar ve Roller sayfaları arasında sekme çubuğu. */
export function UsersTabs() {
  const path = usePathname();
  const tabs = [{ href: "/kullanicilar", label: "Kullanıcılar" }, { href: "/kullanicilar/roller", label: "Roller ve yetkiler" }];
  return (
    <nav className="tabs" aria-label="Kullanıcı yönetimi">
      {tabs.map((t) => <Link key={t.href} href={t.href} aria-current={path === t.href ? "page" : undefined}>{t.label}</Link>)}
    </nav>
  );
}
