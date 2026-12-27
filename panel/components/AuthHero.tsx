import { Brand } from "@/components/Brand";

const POINTS = [
  { title: "Rakamlar kataloğunuzdan gelir",
    icon: <path d="M4 7h16M4 12h16M4 17h10" /> },
  { title: "Emin olmadığını size bırakır",
    icon: <><circle cx="12" cy="8" r="3.2" /><path d="M5.5 20c.6-3.6 3.2-5.6 6.5-5.6s5.9 2 6.5 5.6" /></> },
  { title: "Her işlem kayıtlıdır",
    icon: <><circle cx="12" cy="12" r="8" /><path d="M12 7.5V12l3 2" /></> },
];

/** Giriş ve parola sayfalarının sol tanıtım alanı (aynı kimlik). */
export function AuthHero() {
  return (
    <section className="login-hero" aria-label="Posta Asistan hakkında">
      <div className="login-logo"><Brand href="/login" /></div>
      <div className="login-hero-in">
        <h2 className="login-claim">Müşteri maillerine hızlı, doğru ve <span className="login-accent">kayıtlı cevap.</span></h2>
        <p className="login-sub">Gelen maili anlar, kataloğunuza bakar, cevabı yazar. Siz yalnızca emin olmadıklarını onaylarsınız.</p>

        <figure className="login-mock" aria-label="Örnek ekran: onay bekleyen cevap">
          <div className="mock-bar"><span>Onay bekleyen cevap</span><em>Örnek ekran</em></div>
          <div className="mock-row"><small>Müşteri yazdı</small><p>3 mm 16 mm paslanmaz vida var mı? 200 adet fiyatı nedir?</p></div>
          <div className="mock-row reply"><small>Asistanın cevabı</small>
            <p>Vida 3 mm x 16 mm paslanmaz (V-0316) stokumuzda mevcuttur. Birim fiyat: 1,20 TL + %20 KDV. 200 adet için toplam: 240,00 TL + %20 KDV.</p>
            <span className="mock-ok">Fiyat ve stok kataloğunuzdan doğrulandı</span></div>
          <div className="mock-actions"><span>Düzenle</span><span className="go">Onayla ve gönder</span></div>
        </figure>

        <ul className="login-points">
          {POINTS.map((p) => (
            <li key={p.title}>
              <span className="login-ico" aria-hidden="true">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{p.icon}</svg>
              </span>
              <strong>{p.title}</strong>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
