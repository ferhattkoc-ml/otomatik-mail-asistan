"use client";

import Link from "next/link";
import { Loading, Notice, PageHead } from "@/components/ui";
import { useSettings } from "@/lib/useSettings";

export default function SettingsHub() {
  const { s, error } = useSettings();
  if (!s) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const provider = s.providers.find((p) => p.id === s.provider);
  const mailOk = Boolean((s.mailbox.values && s.mailbox.password_set) || s.oauth.connected);
  const sync = s.catalog_sync?.config;
  const cards = [
    { href: "/ayarlar/model", title: "Yapay zekâ servisi", ok: Boolean(provider?.key_set),
      text: "Maili anlayan servis ve anahtarı.", status: provider?.key_set ? `${provider.label} bağlı` : "Anahtar girilmemiş" },
    { href: "/ayarlar/mail", title: "Mail kutusu", ok: mailOk,
      text: "Müşteri maillerinin geldiği ve cevapların gittiği adres; firma adı.", status: mailOk ? "Bağlı" : "Bağlanmamış" },
    { href: "/ayarlar/gonderim", title: "Otomatik gönderim", ok: s.auto_send.enabled,
      text: "Cevapların kendiliğinden mi gideceği, yoksa onayınızı mı bekleyeceği.", status: s.auto_send.enabled ? "Açık" : "Kapalı" },
    { href: "/ayarlar/katalog-kaynagi", title: "Katalog kaynağı", ok: Boolean(sync),
      text: "Kataloğu elle yüklemek yerine bir adresten veya dosyadan kendiliğinden almak (isteğe bağlı).", status: sync ? "Ayarlı" : "Kullanılmıyor" },
    { href: "/ayarlar/teklif", title: "Teklif", ok: true,
      text: "Müşteriye giden teklif metninde yazan geçerlilik süresi.", status: "Ayarlanabilir" },
    { href: "/ayarlar/web-formu", title: "Web formu", ok: false,
      text: "Sitenizdeki iletişim formundan gelen mesajları da aynı hattan geçirir (isteğe bağlı).", status: "Ayarlardan açılır" },
    { href: "/ayarlar/bildirim", title: "Bildirimler", ok: s.webhook.set,
      text: "Yeni talep ve sorunları Slack gibi bir yere haber verir (isteğe bağlı).", status: s.webhook.set ? `${s.webhook.host} bağlı` : "Kullanılmıyor" },
  ];
  return (
    <>
      <PageHead title="Ayarlar" lead="Her başlığın kendi sayfası var. İlk kurulumda yalnız ilk iki kutu gerekli; diğerleri isteğe bağlıdır." />
      {!s.secrets.ready && <Notice kind="error" title="Sırlar şifrelenemiyor">{s.secrets.problem} Anahtar ve parola kaydetmeden önce bunu düzeltin (docs/KURULUM.md).</Notice>}
      <div className="hub">
        {cards.map((c) => (
          <div className="card hubcard" key={c.href}>
            <div className="top"><h3>{c.title}</h3><span className={`badge ${c.ok ? "ok" : ""}`}>{c.status}</span></div>
            <p>{c.text}</p>
            <div><Link href={c.href} className="btn small">Düzenle</Link></div>
          </div>
        ))}
      </div>
      <p className="hint" style={{ marginTop: 24 }}>Model fiyatları için <Link href="/maliyet">Maliyet</Link>, saklama süresi için <Link href="/gizlilik">Gizlilik</Link>, kullanıcı eklemek için <Link href="/kullanicilar">Kullanıcılar</Link> sayfasına bakın.</p>
    </>
  );
}
