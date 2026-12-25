# Güvenlik

## Açık bildirme

Bir güvenlik açığı bulduysanız **herkese açık bir sorun (issue) açmayın.** GitHub'da bu reponun "Security" sekmesinden "Report a vulnerability" ile özel bildirim yapın (etkin değilse bakımcıya GitHub profilindeki iletişim yoluyla yazın). Bildirimde: etkilenen sürüm, adımlar, etkisi. Bildirimi aldığımızda kısa sürede yanıtlamaya çalışırız; bu bir hizmet düzeyi sözü değildir (gönüllü proje).

## Desteklenen sürümler

Yalnız en son sürüm (0.x). Sürüm öncesi (0.1) projede güvenlik güncellemeleri en son sürüme yapılır.

## Tehdit modeli (özet)

Korunmaya çalışılanlar:

- **Mail yoluyla komut enjeksiyonu:** mail içeriği modele **veri** olarak verilir; model yalnız yapılandırılmış çıktı üretir, hiçbir araç/komut çalıştırmaz. Fiyat ve stok modelden değil kataloğdan gelir; modelin ürettiği her değer mailde geçmiyorsa reddedilir.
- **Sahte gönderen ve cevap döngüleri:** SPF/DKIM/DMARC sonucu kendi sunucunuzun başlığından okunur, başarısızsa otomatik cevap gitmez; otomatik/toplu mail, geri dönen mail ve tatil cevabı cevaplanmaz; görüşme başına cevap tavanı vardır.
- **Maliyet ve mail bombası:** gönderici/alan adı başına saatlik sınır, günlük otomatik gönderim tavanı, isteğe bağlı günlük bütçe.
- **Kişisel veri sızıntısı:** modele giden metinde kişisel veriler maskelenir; denetim kaydına müşteri içeriği yazılmaz; saklama süresi ve silme araçları vardır.
- **Panel:** parolalar argon2 ile özetlenir, oturum belirteci veritabanında yalnız özet olarak durur, değiştiren uçlarda CSRF belirteci, giriş denemesi sınırı, yönetici/operatör rolleri.
- **Sırlar:** API anahtarı, mail parolası, OAuth jetonu ve webhook adresleri ana anahtarla (ortam değişkeni) şifrelenir. Katalog kaynağı ve webhook adresleri yalnız https'tir ve iç ağa çözülüyorsa reddedilir (SSRF).

Kapsam dışı / bilinen sınırlar:

- Sunucunun ele geçirilmesi, disk şifreleme, ağ güvenliği, ters vekil/HTTPS kurulumu işletmenin sorumluluğundadır.
- Ters vekil arkasında giriş sınırı istemci adresini göremeyebilir.
- Maskeleme kural tabanlıdır; serbest metindeki her kişisel veriyi yakalamaz.
- Model sağlayıcısına (Anthropic/OpenAI/Gemini) giden metin o sağlayıcının politikasına tabidir.
- Bu proje üçüncü taraf bir güvenlik denetiminden geçmemiştir.
