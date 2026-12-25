import { api, CatalogState, Health, Settings } from "./api";

export type Step = { id: string; title: string; why: string; done: boolean; href: string; cta: string; detail?: string };

/** İlk kurulum adımları: ayarlardan ve sağlık durumundan türetilir (yalnız yönetici okuyabilir). */
export async function loadSetup(): Promise<{ steps: Step[]; autoSend: boolean; health: Health }> {
  const [s, health, cat, info] = await Promise.all([
    api<Settings>("/api/settings"),
    api<Health>("/api/health"),
    api<CatalogState>("/api/catalog").catch(() => null),
    api<{ topics: { answer: string }[] }>("/api/company-info").catch(() => null),
  ]);
  const answered = info ? info.topics.filter((t) => t.answer.trim()).length : 0;
  const provider = s.providers.find((p) => p.id === s.provider);
  const mailOk = Boolean((s.mailbox.values && s.mailbox.password_set) || s.oauth.connected);
  const steps: Step[] = [
    { id: "model", title: "Yapay zekâ anahtarını girin", done: Boolean(provider?.key_set), href: "/ayarlar/model", cta: "Anahtarı gir",
      why: "Asistan gelen maili anlamak için bir yapay zekâ servisini kullanır (Anthropic, OpenAI veya Google). Bu servisten aldığınız anahtarı bir kez girersiniz.",
      detail: provider?.key_set ? `${provider.label}: …${provider.key_last4}` : undefined },
    { id: "firma", title: "Firma adınızı yazın", done: Boolean(s.company_name.trim()), href: "/ayarlar/mail", cta: "Firma adını gir",
      why: "Müşteriye giden cevapların imzasında bu ad geçer.", detail: s.company_name || undefined },
    { id: "mail", title: "Mail kutunuzu bağlayın", done: mailOk, href: "/ayarlar/mail", cta: "Kutuyu bağla",
      why: "Asistan, müşterilerin yazdığı adresteki gelen kutusunu okur ve cevapları o adresten gönderir.",
      detail: s.mailbox.values ? String(s.mailbox.values.username ?? "") : undefined },
    { id: "katalog", title: "Kataloğunuzu kontrol edin", done: Boolean(cat?.checked_on), href: "/katalog", cta: "Kataloğa bak",
      why: "Fiyat ve stok bilgisi yalnız buradan gelir. Örnek katalog yüklü; kendi ürünlerinizi CSV dosyasıyla yükleyin ya da fiyatların doğru olduğunu onaylayın.",
      detail: cat ? `${cat.versions.find((v) => v.active)?.item_count ?? 0} kayıt` : undefined },
    { id: "bilgi", title: "Firma bilgilerini yazın", done: answered > 0, href: "/firma-bilgileri", cta: "Cevapları yaz",
      why: "Müşteriler \"ne iş yapıyorsunuz, neredesiniz, saatleriniz ne\" gibi soruları da sorar. Cevabını yazdığınız sorulara asistan sizin metninizi gönderir; yazmadığınıza cevap vermez, mail size düşer.",
      detail: info ? `${answered} / ${info.topics.length} soru cevaplı` : undefined },
    { id: "calistir", title: "Asistanı çalıştırın", done: health.state === "calisiyor", href: "/baslarken#calistir", cta: "Nasıl yapılır",
      why: "Panel yalnız yönetim ekranıdır; mailleri işleyen ayrı bir çalıştırıcı program vardır. Çalışınca soldaki durum \"Asistan çalışıyor\" olur." },
  ];
  return { steps, autoSend: s.auto_send.enabled, health };
}
